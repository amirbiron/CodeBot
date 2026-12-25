"""קריאה אחת למודל שפה תואם OpenAI מתוך הוובאפ — החלקים שמשותפים לכל פיצ'ר שעושה אותה.

הצרכנים: "חלץ" בחיפוש בתיעוד (``services/docs_extract_service.py``), "שאל את המסמך" בתצוגת ה-Markdown
(``services/file_ask_service.py``), "סכם את המסמך" באותה תצוגה (``services/file_summary_service.py``), ו"תעשה סדר" בעורך
הציבורי (``services/editor_tidy_service.py``). כולם שולחים בלחיצה אחת הנחיה וטקסט. "חלץ" ו"שאל" מקבלים JSON קטן
ומפענחים אותו ב-:func:`json_object`; "סכם" ו"תעשה סדר" מקבלים טקסט Markdown חופשי, ולכן קוראים ל-
:func:`call_model_answer`, שמחזיר גם את סיבת העצירה של המודל — טקסט שנקטע באמצע נראה אחרת תקין. מה שמשותף לשניים האחרונים
בטיפול בטקסט עצמו — ``services/llm_document.py``. מה ששונה ביניהם — ההנחיה, מקור הטקסט, צורת התשובה, קודי השגיאה וההגדרות — נשאר אצל כל אחד. מה שזהה כתוב כאן
פעם אחת, כדי שכמה עותקים לא יתרחקו זה מזה (R6): הלקוח, תקרת הזמן, מיפוי השגיאות של ה-SDK, הלוג, קריאת ה-JSON מתוך
התשובה, והשדות של האירוע שנשלח בסוף.

**הלקוח סינכרוני** (``openai.OpenAI``), כי הוובאפ רץ ב-Flask עם worker של gevent ואין בו לולאת asyncio
(``docs/observability/asyncio-loop-safety.rst``). לקוח חדש נבנה לכל לחיצה, בלי ניסיון חוזר: התקרה היא אחת ללחיצה,
וניסיון שני היה מתחיל מאוחר ונקטע בה — המשתמש לוחץ שוב.

**תקרת הזמן היא** ``gevent.Timeout`` **על הקריאה כולה.** התקרה של ה-SDK חלה על כל פעולה מול הרשת בנפרד (httpcore2
קובע ``settimeout`` לכל ``recv``), ולכן תשובה שמגיעה טיפה אחרי טיפה עוברת אותה בלי סוף, וה-worker של gevent אינו מגביל
את אורך הבקשה (``wait-without-own-deadline``). ``gevent.Timeout`` נקטע גם באמצע קריאה מהרשת — אבל רק בתהליך שעבר
``monkey.patch_all()``, כמו ה-worker של gunicorn (``gunicorn/workers/ggevent.py``, ``GeventWorker.patch``); בתהליך אחר
הוא חסר אונים (gevent 24.11.1, ``gevent/timeout.py``). לכן כל צרכן בודק את :func:`deadline_enforceable` לפני הקריאה,
ומסרב במקום לרוץ בלי תקרה. ``tests/test_docs_extract_deadline_under_gevent.py`` מודד את זה מול שרת שמטפטף תשובה.

**מה לא נרשם:** הלוג נושא רק את הסוג ואת הקודים של כשל, ולא את גוף השגיאה — הוא טקסט של הספק, ואין ערובה שהוא לא מצטט
את מה שנשלח אליו. השאלה, הטקסט ותשובת המודל אינם נכנסים לא ללוג ולא לאירוע.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

import gevent

from services.llm_endpoint_settings import LlmEndpoint

#: סוגי הכשל של הקריאה למודל (:class:`ModelCallFailed`). כל צרכן ממפה אותם לקודים שלו, למשל ``extract_timeout``.
KIND_TIMEOUT = "timeout"
KIND_QUOTA = "quota"
KIND_FAILED = "failed"

#: התוצאות של האירוע שכל צרכן שולח בסוף (:func:`outcome_event_fields`).
OUTCOME_FOUND = "found"
OUTCOME_NOT_FOUND = "not_found"
OUTCOME_FAILED = "failed"


class ModelCallFailed(Exception):
    """הקריאה למודל נכשלה בכשל צפוי: ``kind`` הוא אחד מ-``KIND_*``, ``http_status`` הסטטוס שמתאים לו, ו-``detail``
    לאבחון בלבד (סטטוס של הספק, או שם המחלקה של החריגה) — בלי טקסט של הספק."""

    def __init__(self, kind: str, http_status: int, detail: str = "") -> None:
        super().__init__(kind)
        self.kind = kind
        self.http_status = http_status
        self.detail = detail


class AnswerFormError(Exception):
    """תשובת המודל אינה JSON של אובייקט. ``reason`` — ``empty``, ``not_json`` או ``not_an_object``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def deadline_enforceable() -> bool:
    """האם ``gevent.Timeout`` יכול לקטוע קריאה מהרשת בתהליך הזה: רק כש-``socket`` ו-``ssl`` הוחלפו בגרסאות
    השיתופיות של gevent (``gevent.monkey.is_module_patched``, ``gevent/monkey/_state.py``)."""
    from gevent.monkey import is_module_patched

    return is_module_patched("socket") and is_module_patched("ssl")


def openai_client(endpoint: LlmEndpoint, timeout_seconds: float) -> Any:
    """לקוח ל-``endpoint``. ``timeout`` הוא תקרה לכל פעולה מול הרשת, כדי שלא תהיה ארוכה מהקריאה כולה (ברירת המחדל
    של ה-SDK היא 600 שניות, ``openai/_constants.py``, ``DEFAULT_TIMEOUT``). בלי ניסיון חוזר (``max_retries=0``)."""
    import openai  # ייבוא של כ-0.4 שניות, ולכן רק כשבאמת קוראים למודל ולא ברינדור של עמוד

    return openai.OpenAI(
        api_key=endpoint.api_key, base_url=endpoint.base_url, timeout=timeout_seconds, max_retries=0
    )


def log_provider_failure(exc: Exception, logger: logging.Logger, label: str) -> None:
    """בלוג רק הסוג והקודים: גוף השגיאה הוא טקסט של הספק, ואין ערובה שהוא לא מצטט את מה שנשלח אליו."""
    import openai

    status = exc.status_code if isinstance(exc, openai.APIStatusError) else None
    request_id = exc.request_id if isinstance(exc, openai.APIStatusError) else None
    code = exc.code if isinstance(exc, openai.APIError) else None
    logger.warning(
        "%s: the model call failed: %s status=%s code=%s request_id=%s",
        label, type(exc).__name__, status, code, request_id,
    )


#: סיבת העצירה של מודל שסיים את התשובה בעצמו (``finish_reason`` של ``Choice`` ב-openai 3.36.1,
#: ``openai/types/chat/chat_completion.py``). כל ערך אחר — ``length``, ``content_filter`` ועוד — אומר שהתשובה לא הסתיימה
#: כמו שהמודל התכוון.
FINISH_REASON_STOP = "stop"


@dataclass(frozen=True)
class ModelAnswer:
    """התשובה של המודל: ``content`` — התוכן (``None`` כשאין בתשובה בחירה); ``finish_reason`` — סיבת העצירה כמו שהספק
    החזיר אותה, או ``None`` כשאין בחירה."""

    content: object
    finish_reason: Optional[str]


def call_model(
    endpoint: LlmEndpoint,
    messages: List[Dict[str, str]],
    client_factory: Callable[[LlmEndpoint], Any],
    *,
    deadline_seconds: float,
    logger: logging.Logger,
    label: str,
    reasoning_effort: Optional[str] = None,
) -> object:
    """תוכן התשובה של המודל (``None`` כשאין בה בחירה), או :class:`ModelCallFailed` — :func:`call_model_answer` בלי סיבת
    העצירה, לצרכנים שמפענחים JSON ממילא ("חלץ" ו"שאל"): תשובה שנקטעה אינה JSON שלם, והפענוח שלהם נכשל עליה."""
    return call_model_answer(
        endpoint, messages, client_factory, deadline_seconds=deadline_seconds, logger=logger, label=label,
        reasoning_effort=reasoning_effort,
    ).content


def call_model_answer(
    endpoint: LlmEndpoint,
    messages: List[Dict[str, str]],
    client_factory: Callable[[LlmEndpoint], Any],
    *,
    deadline_seconds: float,
    logger: logging.Logger,
    label: str,
    reasoning_effort: Optional[str] = None,
    temperature: Optional[float] = None,
    max_completion_tokens: Optional[int] = None,
    store: Optional[bool] = None,
) -> ModelAnswer:
    """התשובה של המודל — התוכן וסיבת העצירה (:class:`ModelAnswer`) — או :class:`ModelCallFailed`. חריגה שאינה של
    ה-SDK — באג — עולה כמו שהיא.

    הפרמטרים הם ``model`` ו-``messages``: הם מופיעים בכל הדוגמאות של ``chat.completions.create`` בעמוד התאימות ל-OpenAI
    של Gemini (https://aistudio.google.com/docs/openai, נקרא 28.11.2026). ``response_format`` לא מופיע שם ולא נשלח.
    ``logger`` ו-``label`` הם של הצרכן, כדי שהלוג יגיד איזה פיצ'ר נכשל (``docs extract: ...``).

    **פרמטר רשות נשלח רק כשהצרכן העביר אותו**, ולכן הבקשות של "חלץ", "שאל" ו"סכם" נשארות בלי הפרמטרים שרק "תעשה סדר"
    שולח — ``temperature``, ``max_completion_tokens`` ו-``store`` — שהראשון מהם לא נבדק מול Gemini, והשניים האחרים אינם
    בעמוד התאימות שלו. השלושה מופיעים בחתימה של ``Completions.create`` ב-openai 3.36.1
    (``openai/resources/chat/completions/completions.py``). מה כל אחד עושה כאן — ``services/editor_tidy_service.py``.

    **``reasoning_effort``** — רמת החשיבה, ונשלח רק כשהצרכן מעביר אותו (``FILE_ASK_REASONING_EFFORT`` של "שאל את
    המסמך"); בלעדיו הבקשה בלי הפרמטר, והמודל עובד בברירת המחדל שלו. עובר כמו שהוא, בלי רשימה של ערכים: הרמות הנתמכות
    שונות בין מודלים, וערך שהמודל אינו תומך בו חוזר כשגיאה של הספק — כמו כל כשל אחר כאן. מקורות: הפרמטר ב-
    ``Completions.create`` של openai 3.36.1 (``openai/resources/chat/completions/completions.py``, נכנס לגוף הבקשה בשם
    ``reasoning_effort``; הטיפוס ``Literal`` הוא רמז לבודק טיפוסים, ולא נבדק בזמן ריצה); ובעמוד התאימות של Gemini
    (נקרא 3.12.2026) — הוא ממופה ל-``thinking_level`` / ``thinking_budget``, *"so they can't be used at the same time"*,
    ולכן ``thinking_level`` עצמו לא נשלח מכאן.
    """
    import openai

    params: Dict[str, Any] = {"model": endpoint.model, "messages": messages}
    optional = {
        "reasoning_effort": reasoning_effort,
        "temperature": temperature,
        "max_completion_tokens": max_completion_tokens,
        "store": store,
    }
    # ``is not None`` ולא אמת בוליאנית: ``temperature`` של 0 ו-``store`` של ``False`` הם ערכים שצריך לשלוח
    params.update({name: value for name, value in optional.items() if value is not None})
    timer = gevent.Timeout(deadline_seconds)
    timer.start()
    try:
        with client_factory(endpoint) as client:
            response = client.chat.completions.create(**params)
    except gevent.Timeout as fired:
        # ``Timeout`` הוא ``BaseException``, ולכן ה-SDK לא תופס אותו בדרך (``request`` ב-``openai/_base_client.py``
        # תופס רק את החריגות של הרשת ושל ה-SDK). ייתכן שזו תקרה של מי שקרא לנו, ואז היא לא שלנו להשתיק.
        if fired is not timer:
            raise
        logger.warning("%s: the model did not answer within %.0f seconds", label, deadline_seconds)
        raise ModelCallFailed(KIND_TIMEOUT, 504) from None
    # המחלקות הספציפיות לפני מחלקות הבסיס שלהן.
    except openai.RateLimitError as exc:
        log_provider_failure(exc, logger, label)
        raise ModelCallFailed(KIND_QUOTA, 429) from exc
    except openai.APITimeoutError as exc:
        log_provider_failure(exc, logger, label)
        raise ModelCallFailed(KIND_TIMEOUT, 504) from exc
    except openai.APIStatusError as exc:
        log_provider_failure(exc, logger, label)
        raise ModelCallFailed(KIND_FAILED, 502, detail=f"status {exc.status_code}") from exc
    except openai.OpenAIError as exc:
        # מחלקת הבסיס של כל שגיאות ה-SDK (חיבור, תשובה שלא בצורה, אימות) — והמצב "הקריאה למודל נכשלה" הוצהר
        # לכל אחת מהן.
        log_provider_failure(exc, logger, label)
        raise ModelCallFailed(KIND_FAILED, 502, detail=type(exc).__name__) from exc
    finally:
        timer.close()
    choice = response.choices[0] if response.choices else None
    if choice is None:
        logger.warning("%s: the model returned no choices", label)
        return ModelAnswer(content=None, finish_reason=None)
    if choice.finish_reason != FINISH_REASON_STOP:
        logger.warning("%s: the model stopped with finish_reason=%s", label, choice.finish_reason)
    return ModelAnswer(content=choice.message.content, finish_reason=choice.finish_reason)


def json_object(content: object) -> Dict[str, Any]:
    """האובייקט שבתשובת המודל, או :class:`AnswerFormError`. ה-JSON נקרא מה-``{`` הראשון ב-``raw_decode``, כך שגדר קוד
    או משפט לפניו לא מפריעים — ולא ברג'קס חמדן, שנשבר על ``}`` בטקסט שאחריו."""
    if not isinstance(content, str) or not content.strip():
        raise AnswerFormError("empty")
    start = content.find("{")
    if start < 0:
        raise AnswerFormError("not_json")
    try:
        data, _end = json.JSONDecoder().raw_decode(content, start)
    except json.JSONDecodeError:
        raise AnswerFormError("not_json") from None
    if not isinstance(data, dict):
        raise AnswerFormError("not_an_object")
    return data


def outcome_event_fields(outcome: str, code: Optional[str], model: Optional[str], started: float,
                         clock: Callable[[], float]) -> Dict[str, Any]:
    """השדות של האירוע שצרכן שולח בסוף כל קריאה: ``outcome`` (``OUTCOME_*``), ``code`` של כשל או ``None``, ``model``
    מההגדרות או ``None`` כשהן לא מוגדרות, ו-``duration_ms``. כשל נשלח ב-``warning``. בלי השאלה, הטקסט והתשובה."""
    return {
        "severity": "warning" if outcome == OUTCOME_FAILED else "info",
        "outcome": outcome,
        "code": code,
        "model": model,
        "duration_ms": int(round((clock() - started) * 1000)),
    }
