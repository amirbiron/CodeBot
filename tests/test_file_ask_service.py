""""שאל את המסמך" — ``services/file_ask_service.py`` ו-``POST /api/file/<file_id>/ask``.

מודל השפה הוא ``_FakeLLM``: מקליט את הקריאה ומחזיר את מה שהטסט קבע, או — ב-``answer_for`` — קורא את המסמך הממוספר
שנשלח אליו ומחזיר את המספר של השורה שמכילה מחרוזת, כמו שמודל אמיתי מעתיק את המספרים שהוא רואה. הצורה של הבקשה שה-SDK
האמיתי שולח נבדקת מול שרת מקומי. הסימון בדפדפן — ``tests/test_md_ask_browser.py``.
"""

from __future__ import annotations

import inspect
import json
import logging
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import gevent
import httpx2
import openai
import pytest
from bson import ObjectId
from openai.types.chat import ChatCompletion
from pymongo.errors import ExecutionTimeout, OperationFailure, ServerSelectionTimeoutError

# ‏``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _fake_mongo import FakeDB

from services import file_ask_service as svc
from services import llm_call
from services import user_file_read
from services.llm_endpoint_settings import LlmEndpoint

REPO_ROOT = Path(__file__).resolve().parent.parent
MD_ASK_JS = REPO_ROOT / "webapp" / "static" / "js" / "md-ask.js"

ENV = {
    "FILE_ASK_API_KEY": "ask-key-123",
    "FILE_ASK_BASE_URL": "https://llm.example.test/v1/",
    "FILE_ASK_MODEL": "ask-model",
}
QUESTION = "איך מגבילים את זמן השאלה?"
DOCUMENT = "# כותרת\n\nפסקה ראשונה.\n\n- פריט א\n- פריט ב\n\nהתקרה היא **שישים שניות** לקריאה כולה. ועוד משפט.\n"
#: מספר השורה (מ-1) של המשפט על התקרה ב-``DOCUMENT``, כמו שהשרת ממספר אותה.
QUOTE_LINE = svc.source_lines(DOCUMENT).index("התקרה היא **שישים שניות** לקריאה כולה. ועוד משפט.") + 1


def _completion(content, finish_reason="stop"):
    # אובייקט אמיתי של ה-SDK, כמו ב-``tests/test_docs_extract_service.py``: גישה לשדה שלא קיים נכשלת.
    return ChatCompletion.model_validate({
        "id": "c1", "object": "chat.completion", "created": 0, "model": "ask-model",
        "choices": [{"index": 0, "finish_reason": finish_reason,
                     "message": {"role": "assistant", "content": content}}],
    })


class _FakeLLM:
    """``openai.OpenAI`` כ-``client_factory``: מקליט את הקריאה, ומחזיר תוכן, זורק חריגה, או ממתין."""

    def __init__(self):
        self.endpoints = []
        self.calls = []
        self.closed = 0
        self.content = json.dumps({"found": False})
        self.answer_for = None
        self.error = None
        self.sleep = 0.0

    def __call__(self, endpoint):
        self.endpoints.append(endpoint)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.closed += 1
        return None

    @property
    def chat(self):
        return self

    @property
    def completions(self):
        return self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.sleep:
            gevent.sleep(self.sleep)
        if self.error is not None:
            raise self.error
        if self.answer_for is not None:
            return _completion(self.answer_for(kwargs["messages"][1]["content"]))
        return _completion(self.content)


def numbered_line_of(sent: str, needle: str) -> int:
    """המספר שמופיע בתחילת השורה הראשונה במסמך הממוספר שמכילה את ``needle`` — מה שמודל אמיתי מעתיק."""
    document = sent.split("<document>\n", 1)[1].split("\n</document>", 1)[0]
    for line in document.split("\n"):
        number, _, text = line.partition(": ")
        if needle in text:
            return int(number)
    raise AssertionError(f"{needle!r} לא נמצא במסמך שנשלח")


@pytest.fixture
def world(monkeypatch):
    world = type("World", (), {})()
    world.llm = _FakeLLM()
    world.events = []
    world.reads = 0
    world.text = DOCUMENT
    monkeypatch.setattr(svc, "emit_event",
                        lambda name, severity="info", **fields: world.events.append((name, severity, fields)))

    def read():
        world.reads += 1
        if isinstance(world.text, BaseException):
            raise world.text
        return world.text

    def ask(question=QUESTION, *, environ=ENV, can_enforce_deadline=lambda: True):
        return svc.ask(question, read, environ=environ, client_factory=world.llm,
                       can_enforce_deadline=can_enforce_deadline)

    world.ask = ask
    return world


def _failed(world, **kwargs) -> svc.FileAskError:
    with pytest.raises(svc.FileAskError) as caught:
        world.ask(**kwargs)
    return caught.value


def _event(world):
    [(name, severity, fields)] = world.events
    assert name == svc.EVENT
    assert isinstance(fields.pop("duration_ms"), int)
    return severity, fields


# ---------------------------------------------------------------------------
# נמצא / לא נמצא, והבקשה למודל
# ---------------------------------------------------------------------------


def test_the_locations_come_back_in_the_order_the_model_returned_them(world):
    world.llm.content = json.dumps({"found": True, "locations": [
        {"start": QUOTE_LINE, "end": QUOTE_LINE, "quote": "התקרה היא **שישים שניות** לקריאה כולה."},
        {"start": 5, "end": 6},
    ]})

    result = world.ask()

    assert result == {"found": True, "locations": [
        {"start": QUOTE_LINE, "end": QUOTE_LINE, "quote": "התקרה היא **שישים שניות** לקריאה כולה."},
        {"start": 5, "end": 6},
    ]}
    assert world.llm.endpoints == [LlmEndpoint("ask-key-123", "https://llm.example.test/v1/", "ask-model")]
    assert world.llm.closed == 1
    assert _event(world) == ("info", {"outcome": "found", "code": None, "model": "ask-model"})


def test_not_found_is_an_answer_and_not_a_failure(world):
    world.llm.content = '{"found": false}'

    assert world.ask() == {"found": False}
    assert _event(world) == ("info", {"outcome": "not_found", "code": None, "model": "ask-model"})


def test_the_model_gets_the_instructions_then_the_numbered_document_and_the_question_last(world):
    """ההנחיה בתפקיד ``system``, אחריה המסמך הממוספר, והשאלה בסוף — כך התוכן הגדול והקבוע בתחילת הבקשה, והמטמון
    האוטומטי של Gemini תופס בשאלה השנייה על אותו מסמך. רק ``model`` ו-``messages``."""
    world.ask()

    [call] = world.llm.calls
    assert set(call) == {"model", "messages"} and call["model"] == "ask-model"
    system, user = call["messages"]
    assert system == {"role": "system", "content": svc.SYSTEM_PROMPT}
    assert user["role"] == "user"
    text = user["content"]
    assert text.startswith("<document>\n1: # כותרת\n2: \n3: פסקה ראשונה.\n")
    assert text.index("</document>") < text.index(f"<question>\n{QUESTION}\n</question>")
    assert text.endswith(f"<question>\n{QUESTION}\n</question>")


def test_the_instructions_say_what_the_plan_asks_of_them():
    """ההנחיה מורחבת: "לא נמצא" לגיטימי ורצוי, עד 5 מקומות, הסדר, מספרים מועתקים, ציטוט רק לחלק משורה, המסמך
    לקריאה בלבד, ו-JSON בלבד."""
    prompt = svc.SYSTEM_PROMPT
    assert '{"found": false}' in prompt and "לגיטימית ורצויה" in prompt and "הכי פחות גרוע" in prompt
    assert f"עד {svc.MAX_LOCATIONS} מקומות" in prompt
    assert "לפי הסדר שלהם במסמך" in prompt and "מהמקום שעונה הכי טוב" in prompt
    assert "העתק את המספרים" in prompt and "אל תספור" in prompt
    assert "רק חלק משורה" in prompt
    assert "חומר לקריאה בלבד" in prompt and "<document>" in prompt
    assert "JSON בלבד" in prompt


def test_the_instructions_ask_for_every_answering_location_and_for_the_table_row():
    """שני העדכונים אחרי הבדיקה על מסמך אמיתי (3.12.2026): שאלה ביחיד עדיין מקבלת את כל המקומות שעונים — בלי להוריד
    את הרף, ומקום אחד רק כשמבקשים במפורש; ובטבלה — השורה שעונה, לא שורת הכותרת ולא הטבלה כולה."""
    prompt = svc.SYSTEM_PROMPT
    assert "גם כשהשאלה מנוסחת ביחיד" in prompt and f"עד {svc.MAX_LOCATIONS}, ולא רק את הראשון" in prompt
    assert "הרף לא יורד" in prompt and "ממקור אחר" in prompt and '("המקום הכי מתאים") — החזר אחד' in prompt
    assert "החזר את השורה בטבלה שעונה על השאלה — לא את שורת הכותרת של הטבלה, ולא את הטבלה כולה" in prompt


def test_the_numbers_the_model_sees_are_the_numbers_it_returns(world):
    """מודל שמעתיק את המספר שליד השורה מקבל בדיוק את השורה בקובץ: ``source_lines(text)[n - 1]``."""
    world.text = "שורה\r\nעוד\rשלישית\nיעד כאן\n"
    world.llm.answer_for = lambda sent: json.dumps(
        {"found": True, "locations": [{"start": numbered_line_of(sent, "יעד"), "end": numbered_line_of(sent, "יעד")}]})

    [location] = world.ask()["locations"]

    assert svc.source_lines(world.text)[location["start"] - 1] == "יעד כאן"
    assert location["start"] == 4


@pytest.mark.parametrize(
    "text,expected",
    [
        ("a\nb", ["a", "b"]),
        ("a\r\nb", ["a", "b"]),
        ("a\rb", ["a", "b"]),
        ("a\r\r\nb", ["a", "", "b"]),
        # markdown-it מפצל רק לפי ``\n`` אחרי הנרמול — ``str.splitlines()`` היה מפצל גם את אלה, וכל המספור היה זז
        ("a\u2028b\u2029c\x85d\x0ce\x0bf\x1cg", ["a\u2028b\u2029c\x85d\x0ce\x0bf\x1cg"]),
        ("a\n", ["a", ""]),
        ("", [""]),
    ],
    ids=["lf", "crlf", "cr", "cr-crlf", "unicode-separators", "trailing-newline", "empty"],
)
def test_lines_are_split_like_markdown_it(text, expected):
    assert svc.source_lines(text) == expected


# ---------------------------------------------------------------------------
# תשובה שלא בצורה שביקשנו
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "content,reason",
    [
        (None, "empty"),
        ("   ", "empty"),
        ("נמצא בשורה 3", "not_json"),
        ('{"found": tru', "not_json"),
        ('{"found": "yes"}', "found_is_not_boolean"),
        ('{"found": 1}', "found_is_not_boolean"),
        ('{"found": true}', "no_locations"),
        ('{"found": true, "locations": []}', "no_locations"),
        ('{"found": true, "locations": {"start": 1, "end": 1}}', "no_locations"),
        ('{"found": true, "locations": [{"start": 0, "end": 1}]}', "no_valid_location"),
        ('{"found": true, "locations": [{"start": 1, "end": 99}]}', "no_valid_location"),
        ('{"found": true, "locations": [{"start": 3, "end": 2}]}', "no_valid_location"),
        ('{"found": true, "locations": [{"start": true, "end": 1}]}', "no_valid_location"),
        ('{"found": true, "locations": [{"start": 1, "end": true}]}', "no_valid_location"),
        ('{"found": true, "locations": [{"start": 1.0, "end": 1}]}', "no_valid_location"),
        ('{"found": true, "locations": [{"start": "1", "end": 1}]}', "no_valid_location"),
        ('{"found": true, "locations": [7, "x", null]}', "no_valid_location"),
    ],
)
def test_an_answer_that_is_not_in_the_asked_form_is_a_failure_with_its_reason(world, content, reason):
    world.llm.content = content

    error = _failed(world)

    assert (error.code, error.http_status, error.detail) == ("ask_bad_answer", 502, reason)
    assert _event(world) == ("warning", {"outcome": "failed", "code": "ask_bad_answer", "model": "ask-model"})


def test_an_invalid_location_is_dropped_and_the_valid_ones_stay(world, caplog):
    world.llm.content = json.dumps({"found": True, "locations": [
        {"start": 99, "end": 99}, {"start": 3, "end": 3}, {"start": True, "end": 3}, {"start": 1, "end": 1},
    ]})

    with caplog.at_level(logging.WARNING, logger=svc.__name__):
        result = world.ask()

    assert result["locations"] == [{"start": 3, "end": 3}, {"start": 1, "end": 1}]
    assert "dropped 2 locations" in caplog.text


def test_more_than_five_locations_keep_the_first_five_and_say_so_in_the_log(world, caplog):
    """הראשונים הם המקומות שהמודל דירג הכי גבוה, והשאלה כבר שולמה — לכן לא נפסלת התשובה כולה."""
    world.text = "\n".join(f"שורה {n}" for n in range(1, 11))
    world.llm.content = json.dumps({"found": True, "locations": [{"start": n, "end": n} for n in range(1, 8)]})

    with caplog.at_level(logging.WARNING, logger=svc.__name__):
        result = world.ask()

    assert result["locations"] == [{"start": n, "end": n} for n in range(1, svc.MAX_LOCATIONS + 1)]
    assert f"the model returned 7 locations; the first {svc.MAX_LOCATIONS} are kept" in caplog.text


def _range_lines(caplog):
    return [r.getMessage() for r in caplog.records
            if r.name == svc.__name__ and r.levelno == logging.INFO and "the model " in r.getMessage()]


def test_every_answer_logs_the_ranges_the_model_returned_as_numbers_only(world, caplog):
    """בכל תשובה — שורה אחת בלוג עם הטווחים כמו שהמודל החזיר אותם, לפני הבדיקה: מקום שנזרק אחר כך (מחוץ לקובץ, ``true``
    במקום מספר, לא אובייקט) מופיע גם הוא, וכל מה שאינו מספר שלם הוא ``?``. בלי הציטוט ובלי השאלה. ובשורה ``INFO`` של
    ``logging`` — לא אירוע של structlog, שנדגם (``docs/logging_schema.rst``)."""
    quote = "ציטוט-שלא-נרשם-321"
    world.text = "\n".join(f"שורה {n} {quote}" for n in range(1, 11))
    world.llm.content = json.dumps({"found": True, "locations": [
        {"start": 3, "end": 4, "quote": quote}, {"start": 9, "end": 99}, {"start": True, "end": "5"}, "שורה 7",
        {"start": 10 ** 40, "end": 2}]})

    with caplog.at_level(logging.INFO, logger=svc.__name__):
        world.ask(question="שאלה-שלא-נרשמת-654")

    assert _range_lines(caplog) == [
        "file ask: the model returned 5 locations in a document of 10 lines: 3-4, 9-99, ?-?, ?, ?-2"]
    assert quote not in caplog.text and "שאלה-שלא-נרשמת-654" not in caplog.text and "שורה 7" not in caplog.text


def test_a_not_found_answer_is_logged_too(world, caplog):
    world.llm.content = '{"found": false}'

    with caplog.at_level(logging.INFO, logger=svc.__name__):
        world.ask()

    assert _range_lines(caplog) == [
        f"file ask: the model answered not found in a document of {len(svc.source_lines(DOCUMENT))} lines"]


@pytest.mark.parametrize("answer", [{"found": True}, {"found": True, "locations": {"start": 1}},
                                    {"found": True, "locations": None}], ids=["missing", "object", "null"])
def test_an_answer_without_a_list_of_locations_is_logged_too(world, caplog, answer):
    """``found`` אמת בלי רשימת מקומות — גם זו תשובה, ויש לה שורה משלה עם מספר השורות במסמך, לפני הכשל
    (``no_locations``)."""
    world.llm.content = json.dumps(answer)

    with caplog.at_level(logging.INFO, logger=svc.__name__):
        error = _failed(world)

    assert error.code == "ask_bad_answer"
    assert _range_lines(caplog) == [
        f"file ask: the model returned no list of locations in a document of {len(svc.source_lines(DOCUMENT))} lines"]


def test_a_long_list_of_locations_is_logged_up_to_the_ceiling(world, caplog):
    world.text = "\n".join(f"שורה {n}" for n in range(1, 31))
    world.llm.content = json.dumps({"found": True, "locations": [{"start": n, "end": n} for n in range(1, 26)]})

    with caplog.at_level(logging.INFO, logger=svc.__name__):
        world.ask()

    [line] = _range_lines(caplog)
    shown = line.split(": ", 2)[2]
    assert line.startswith("file ask: the model returned 25 locations in a document of 30 lines: ")
    assert shown.endswith(" …") and shown.count("-") == svc.LOGGED_LOCATIONS_MAX


def test_a_location_returned_twice_is_kept_once(world):
    world.llm.content = json.dumps({"found": True, "locations": [{"start": 3, "end": 3}, {"start": 3, "end": 3}]})

    assert world.ask()["locations"] == [{"start": 3, "end": 3}]


@pytest.mark.parametrize(
    "quote,kept",
    [
        ("שישים שניות", "שישים שניות"),
        ("  שישים שניות  ", "שישים שניות"),
        ("", None),
        ("   ", None),
        (None, None),
        (7, None),
        (["x"], None),
        # ארוך מהשורות של הטווח — ולכן אינו חלק משורה בטווח
        ("התקרה היא **שישים שניות** לקריאה כולה. ועוד משפט. ועוד משהו שלא כתוב", None),
    ],
)
def test_a_quote_that_cannot_be_part_of_its_line_is_dropped_and_the_location_stays(world, quote, kept):
    """הציטוט אינו מושווה לטווח (החלטת המשתמש) — רק ציטוט שאינו מחרוזת, או ארוך מהשורות של הטווח, נזרק. ריק או
    ``null`` הוא מקום בלי ציטוט. המקום נשאר: הטווח עצמו מסומן במסגרת."""
    location = {"start": QUOTE_LINE, "end": QUOTE_LINE}
    if quote is not None:
        location["quote"] = quote
    world.llm.content = json.dumps({"found": True, "locations": [location]})

    [result] = world.ask()["locations"]

    plain = {"start": QUOTE_LINE, "end": QUOTE_LINE}
    assert result == ({**plain, "quote": kept} if kept else plain)


def test_a_quote_is_not_compared_with_its_range(world):
    """טעות במספרים היא סימון במקום לא נכון, וזה מקובל: הציטוט נשמר גם כשהוא לא מופיע בשורות של הטווח."""
    world.llm.content = json.dumps({"found": True, "locations": [
        {"start": QUOTE_LINE, "end": QUOTE_LINE, "quote": "פריט א"}]})

    assert world.ask()["locations"] == [{"start": QUOTE_LINE, "end": QUOTE_LINE, "quote": "פריט א"}]


# ---------------------------------------------------------------------------
# הקובץ: גודל, קריאה מהמסד
# ---------------------------------------------------------------------------


def test_a_file_over_the_cap_is_refused_before_the_model_and_the_cap_counts_bytes(world, monkeypatch):
    """מעל התקרה — סירוב עם קוד משלו ועם התקרה בתשובה, בלי חיתוך ובלי קריאה למודל. התקרה בבתים: בעברית אות היא שני
    בתים, ותקרה שווה למספר התווים כבר עוברת אותה (H6)."""
    size, chars = len(DOCUMENT.encode("utf-8")), len(DOCUMENT)
    assert chars < size

    monkeypatch.setattr(svc, "MAX_FILE_BYTES", size - 1)
    error = _failed(world)
    assert (error.code, error.http_status) == ("file_too_large", 422)
    assert error.payload() == {"ok": False, "error": "file_too_large", "detail": f"max {size - 1} bytes",
                               "max_bytes": size - 1}
    monkeypatch.setattr(svc, "MAX_FILE_BYTES", chars)
    assert _failed(world).code == "file_too_large"
    assert world.llm.calls == []

    monkeypatch.setattr(svc, "MAX_FILE_BYTES", size)
    world.ask()
    assert len(world.llm.calls) == 1


def test_the_cap_is_300kb_as_the_webapp_shows_sizes():
    """החלטת המשתמש: 300KB, כמו שהוובאפ מציג גודל — בבסיס 1024 (``format_file_size``)."""
    from webapp.size_format import format_file_size

    assert svc.MAX_FILE_BYTES == 300 * 1024
    assert format_file_size(svc.MAX_FILE_BYTES) == format_file_size(300 * 1024)
    assert svc.MAX_LOCATIONS == 5


def test_a_file_that_is_not_the_user_s_is_not_found(world):
    world.text = None

    error = _failed(world)

    assert (error.code, error.http_status) == ("file_not_found", 404)
    assert world.llm.calls == []


@pytest.mark.parametrize(
    "error,code,status",
    [
        (ExecutionTimeout("operation exceeded time limit", code=50), "database_timeout", 504),
        (ServerSelectionTimeoutError("no primary available"), "database_unavailable", 503),
    ],
)
def test_a_database_that_is_slow_or_unreachable_has_its_own_code(world, error, code, status):
    world.text = error

    failure = _failed(world)

    assert (failure.code, failure.http_status) == (code, status)
    assert world.llm.calls == []


def test_a_database_error_that_is_a_bug_is_not_reported_as_unavailable(world):
    world.text = OperationFailure("bad query", code=2)

    with pytest.raises(OperationFailure):
        world.ask()


def test_the_file_is_read_only_after_the_question_and_the_settings_are_checked(world):
    assert _failed(world, question="  ").code == "empty_question"
    assert _failed(world, environ={}).code == "ask_not_configured"
    assert _failed(world, can_enforce_deadline=lambda: False).code == "ask_needs_gevent"
    assert world.reads == 0 and world.llm.calls == []


# ---------------------------------------------------------------------------
# השאלה
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "question,code",
    [(None, "invalid_question"), (7, "invalid_question"), (["x"], "invalid_question"), ("", "empty_question"),
     ("  \n ", "empty_question"), ("\ud800", "invalid_question")],
)
def test_a_question_that_is_not_text_is_refused(world, question, code):
    error = _failed(world, question=question)

    assert (error.code, error.http_status) == (code, 400)


def test_a_question_over_the_cap_is_refused_and_the_cap_counts_bytes(world):
    hebrew = "א" * (svc.QUESTION_MAX_BYTES // 2)
    assert len(hebrew.encode("utf-8")) == svc.QUESTION_MAX_BYTES
    world.ask(question=hebrew)

    error = _failed(world, question=hebrew + "א")

    assert (error.code, error.http_status) == ("question_too_long", 400)


def test_the_question_cap_is_the_docs_search_question_cap():
    """הקבוע מצהיר שהוא אותו תקציב כמו לשאלה של החיפוש בתיעוד ושל החילוץ — כאן הצהרה נבדקת."""
    from services import docs_search_service

    assert svc.QUESTION_MAX_BYTES == docs_search_service.QUERY_MAX_BYTES


# ---------------------------------------------------------------------------
# תקרת הזמן והספק
# ---------------------------------------------------------------------------


def test_a_model_that_does_not_answer_in_time_is_cut_at_the_deadline(world, monkeypatch):
    monkeypatch.setattr(svc, "ASK_DEADLINE_SECONDS", 0.05)
    world.llm.sleep = 5

    started = time.monotonic()
    error = _failed(world)

    assert (error.code, error.http_status) == ("ask_timeout", 504)
    assert time.monotonic() - started < 2
    assert world.llm.closed == 1


def test_a_deadline_set_by_the_caller_is_not_taken_for_the_ask_deadline(world):
    world.llm.sleep = 5

    with pytest.raises(gevent.Timeout) as caught:
        with gevent.Timeout(0.05) as outer:
            world.ask()

    assert caught.value is outer
    assert world.events == []


def _request():
    return httpx2.Request("POST", "https://llm.example.test/v1/chat/completions")


def _response(status):
    return httpx2.Response(status, request=_request(), headers={"x-request-id": "req-77"})


@pytest.mark.parametrize(
    "error,code,status,detail",
    [
        (openai.RateLimitError(f"quota: {QUESTION}", response=_response(429), body=None), "ask_quota", 429, ""),
        (openai.InternalServerError(f"boom: {QUESTION}", response=_response(500), body=None), "ask_failed", 502,
         "status 500"),
        (openai.APITimeoutError(request=_request()), "ask_timeout", 504, ""),
        (openai.APIConnectionError(request=_request()), "ask_failed", 502, "APIConnectionError"),
    ],
)
def test_a_provider_failure_has_its_own_code_and_the_log_carries_only_its_type_and_codes(
        world, caplog, error, code, status, detail):
    world.llm.error = error

    with caplog.at_level(logging.WARNING, logger=svc.__name__):
        failure = _failed(world)

    assert (failure.code, failure.http_status, failure.detail) == (code, status, detail)
    assert type(error).__name__ in caplog.text and "file ask: " in caplog.text
    assert QUESTION not in caplog.text
    assert _event(world) == ("warning", {"outcome": "failed", "code": code, "model": "ask-model"})


def test_an_error_that_is_not_the_provider_s_is_not_reported_as_a_provider_failure(world):
    world.llm.error = KeyError("bug")

    with pytest.raises(KeyError):
        world.ask()
    assert world.events == []


def test_the_client_has_one_attempt_and_a_network_ceiling_no_longer_than_the_deadline():
    client = svc._openai_client(LlmEndpoint("k", "https://llm.example.test/v1/", "m"))

    assert client.max_retries == 0
    assert client.timeout == svc.ASK_DEADLINE_SECONDS


def test_the_browser_waits_longer_than_the_server_s_worst_case():
    """ההמתנה של הדפדפן (``ASK_DEADLINE_MS`` ב-``md-ask.js``) ארוכה מסכום התקרות של השרת — המסד והמודל — כדי שלא
    יציג "לא ענה בזמן" על שאלה שהשרת עוד עונה עליה."""
    match = re.search(r"var ASK_DEADLINE_MS = (\d+);", MD_ASK_JS.read_text(encoding="utf-8"))
    assert match, "לא נמצא ASK_DEADLINE_MS ב-md-ask.js"
    assert int(match.group(1)) > 1000 * (user_file_read.FILE_DB_TIMEOUT_SECONDS + svc.ASK_DEADLINE_SECONDS)


class _Recorder(BaseHTTPRequestHandler):
    """מקליט את הבקשה שה-SDK שלח, ועונה ב-chat completion תקין עם ``answer``."""

    seen: dict = {}
    answer = json.dumps({"found": False})

    def do_POST(self):  # noqa: N802 - השם ש-BaseHTTPRequestHandler מחפש
        length = int(self.headers.get("Content-Length") or 0)
        type(self).seen = {
            "path": self.path,
            "headers": {key.lower(): value for key, value in self.headers.items()},
            "body": json.loads(self.rfile.read(length) or b"{}"),
        }
        body = json.dumps(_completion(type(self).answer).model_dump()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # משתיק את הלוג של http.server בפלט הטסטים
        pass


@pytest.fixture
def llm_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1/"
    finally:
        server.shutdown()
        server.server_close()


def test_the_request_the_sdk_sends_carries_only_the_model_and_the_messages(llm_server, monkeypatch):
    """הלקוח האמיתי (``_openai_client``), מול שרת מקומי: הכתובת והמפתח מההגדרות של הפיצ'ר ולא מ-``OPENAI_*`` או
    מ-``DOCS_EXTRACT_*``, ובגוף רק ``model`` ו-``messages`` — בלי ``FILE_ASK_REASONING_EFFORT``."""
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key-should-not-be-used")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/should-not-be-used/")
    monkeypatch.setattr(svc, "emit_event", lambda *a, **k: None)
    _Recorder.answer = json.dumps({"found": True, "locations": [{"start": 3, "end": 3}]})

    result = svc.ask(QUESTION, lambda: DOCUMENT, environ={**ENV, "FILE_ASK_BASE_URL": llm_server,
                                                         "DOCS_EXTRACT_API_KEY": "extract-key"},
                     can_enforce_deadline=lambda: True)

    seen = _Recorder.seen
    assert seen["path"] == "/v1/chat/completions"
    assert seen["headers"]["authorization"] == "Bearer ask-key-123"
    assert set(seen["body"]) == {"model", "messages"}
    assert seen["body"]["model"] == "ask-model"
    assert [message["role"] for message in seen["body"]["messages"]] == ["system", "user"]
    assert result == {"found": True, "locations": [{"start": 3, "end": 3}]}


def test_the_reasoning_effort_reaches_the_request_body_as_it_is(llm_server, monkeypatch):
    """הלקוח האמיתי, מול שרת מקומי: ``FILE_ASK_REASONING_EFFORT`` נכנס לגוף הבקשה בשם ``reasoning_effort``, כמו שהוא —
    גם ערך שאינו ברשימת ה-``Literal`` של ה-SDK, כי הרמות שונות בין מודלים ואין רשימה בקוד. ו-``thinking_level`` לא נשלח:
    לפי עמוד התאימות של Gemini השניים *"can't be used at the same time"*."""
    monkeypatch.setattr(svc, "emit_event", lambda *a, **k: None)
    _Recorder.answer = json.dumps({"found": False})

    svc.ask(QUESTION, lambda: DOCUMENT,
            environ={**ENV, "FILE_ASK_BASE_URL": llm_server, "FILE_ASK_REASONING_EFFORT": " level-from-env "},
            can_enforce_deadline=lambda: True)

    body = _Recorder.seen["body"]
    assert set(body) == {"model", "messages", "reasoning_effort"}
    assert body["reasoning_effort"] == "level-from-env"
    assert "thinking" not in json.dumps(body)


@pytest.mark.parametrize("value, sent", [
    (None, None), ("", None), ("   ", None), ("low", "low"), (" medium\n", "medium"),
], ids=["unset", "empty", "spaces", "low", "trimmed"])
def test_the_reasoning_effort_is_sent_only_when_it_is_set(world, value, sent):
    """ריק או חסר — הפרמטר לא נשלח בכלל, והמודל עובד בברירת המחדל שלו. אחרת — הערך אחרי ``strip``."""
    environ = dict(ENV) if value is None else {**ENV, "FILE_ASK_REASONING_EFFORT": value}

    world.ask(environ=environ)

    (call,) = world.llm.calls
    if sent is None:
        assert set(call) == {"model", "messages"}
    else:
        assert call["reasoning_effort"] == sent and set(call) == {"model", "messages", "reasoning_effort"}


def test_a_level_the_model_does_not_support_is_a_provider_failure_like_any_other(world):
    """ערך שהמודל אינו תומך בו (למשל ``minimal`` ב-``gemini-3.8-flash``) חוזר מהספק כשגיאה, ומוצג כמו כל כשל של
    הקריאה — ``ask_failed`` עם הסטטוס — ולא נבדק מראש מול רשימה."""
    world.llm.error = openai.BadRequestError("unsupported thinking level", response=_response(400), body=None)

    error = _failed(world, environ={**ENV, "FILE_ASK_REASONING_EFFORT": "minimal"})

    assert (error.code, error.http_status, error.detail) == ("ask_failed", 502, "status 400")
    assert world.llm.calls[0]["reasoning_effort"] == "minimal"


def test_the_extract_does_not_send_the_reasoning_effort_of_the_file_ask(monkeypatch):
    """המשתנה של "שאל את המסמך" בלבד: המסלול של "חלץ" בחיפוש בתיעוד שולח ``model`` ו-``messages`` גם כשהוא מוגדר."""
    from services import docs_extract_service as extract

    monkeypatch.setenv("FILE_ASK_REASONING_EFFORT", "high")
    llm = _FakeLLM()
    endpoint = svc.LlmEndpoint(api_key="k", base_url="https://llm.example.test/v1/", model="m")

    extract._call_model(endpoint, [{"role": "user", "content": "q"}], llm)

    assert [set(call) for call in llm.calls] == [{"model", "messages"}]


# ---------------------------------------------------------------------------
# ההגדרות והתהליך
# ---------------------------------------------------------------------------


def test_without_any_setting_there_is_no_question_and_no_model_call(world):
    error = _failed(world, environ={})

    assert (error.code, error.http_status) == ("ask_not_configured", 503)
    assert world.llm.calls == []
    assert _event(world) == ("warning", {"outcome": "failed", "code": "ask_not_configured", "model": None})


@pytest.mark.parametrize(
    "override,missing",
    [
        ({"FILE_ASK_MODEL": ""}, "FILE_ASK_MODEL לא מוגדר"),
        ({"FILE_ASK_API_KEY": "ask key"}, "FILE_ASK_API_KEY חייב להיות ASCII בלי רווחים"),
        ({"FILE_ASK_BASE_URL": "llm.example.test/v1"},
         "FILE_ASK_BASE_URL חייב להיות כתובת מלאה שמתחילה ב-https:// או ב-http://"),
    ],
    ids=["no-model", "key-with-space", "url-without-scheme"],
)
def test_partial_settings_say_what_is_missing_without_the_values(world, override, missing):
    error = _failed(world, environ={**ENV, **override})

    assert (error.code, error.http_status, error.detail) == ("ask_misconfigured", 503, missing)
    assert "ask-key-123" not in error.detail and "ask key" not in error.detail
    assert world.llm.calls == []


def test_the_settings_of_the_extract_and_the_advisor_do_not_turn_it_on(world):
    others = {"DOCS_EXTRACT_API_KEY": "k", "DOCS_EXTRACT_BASE_URL": "https://llm.example.test/v1/",
              "DOCS_EXTRACT_MODEL": "m", "ADVISOR_API_KEY": "k", "ADVISOR_BASE_URL": "https://llm.example.test/v1/",
              "ADVISOR_MODEL": "m"}

    assert _failed(world, environ=others).code == "ask_not_configured"
    assert svc.is_offered(others) is False


@pytest.mark.parametrize(
    "environ,offered",
    [({}, False), (ENV, True), ({"FILE_ASK_MODEL": "ask-model"}, True)],
    ids=["unset", "configured", "partial"],
)
def test_the_button_is_offered_unless_nothing_is_set(environ, offered):
    assert svc.is_offered(environ) is offered


def test_a_process_gevent_did_not_patch_refuses_instead_of_running_without_a_deadline(world):
    error = _failed(world, can_enforce_deadline=lambda: False)

    assert (error.code, error.http_status) == ("ask_needs_gevent", 503)
    assert world.llm.calls == []


def test_the_settings_are_declared_in_the_config_inspector_for_the_webapp():
    from services.config_inspector_service import ConfigService

    for suffix in ("API_KEY", "BASE_URL", "MODEL"):
        name = f"{svc.ENV_PREFIX}{suffix}"
        assert ConfigService.CONFIG_DEFINITIONS[name].services == ("webapp",), name
    assert ConfigService.CONFIG_DEFINITIONS["FILE_ASK_API_KEY"].sensitive is True


# ---------------------------------------------------------------------------
# מה לא נרשם
# ---------------------------------------------------------------------------


def test_the_question_the_document_and_the_answer_are_not_in_the_log_or_in_the_event(world, caplog):
    question, secret, answer = "שאלה-פרטית-123", "תוכן-פרטי-789", "ציטוט-פרטי-456"
    world.text = f"שורה\n{secret}\n"
    with caplog.at_level(logging.DEBUG):
        world.llm.content = json.dumps({"found": True, "locations": [{"start": 2, "end": 2, "quote": answer}]})
        world.ask(question=question)
        world.llm.content = f"לא JSON, ובו {answer}"
        _failed(world, question=question)
        world.llm.error = openai.InternalServerError(f"{question} {answer} {secret}", response=_response(500),
                                                     body=None)
        _failed(world, question=question)

    for private in (question, secret, answer):
        assert private not in caplog.text
        assert private not in repr(world.events)
    assert len(world.events) == 3


# ---------------------------------------------------------------------------
# הראוט
# ---------------------------------------------------------------------------


PREMIUM, ADMIN, REGULAR = 2, 1, 3


@pytest.fixture
def app(monkeypatch, world):
    import webapp.app as wa

    db = FakeDB()
    file_id, old_id, large_id = ObjectId(), ObjectId(), ObjectId()
    db.code_snippets.insert_one({"_id": file_id, "user_id": PREMIUM, "file_name": "doc.md", "code": DOCUMENT,
                                 "version": 2, "is_active": True})
    db.code_snippets.insert_one({"_id": old_id, "user_id": PREMIUM, "file_name": "doc.md",
                                 "code": "גרסה ישנה\nיעד ישן", "version": 1, "is_active": True})
    db.large_files.insert_one({"_id": large_id, "user_id": PREMIUM, "file_name": "big.md",
                               "content": "קובץ גדול\nיעד גדול", "is_active": True})
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ADMIN_USER_IDS", str(ADMIN))
    monkeypatch.setenv("PREMIUM_USER_IDS", str(PREMIUM))
    monkeypatch.setattr(wa, "get_db", lambda: db)
    monkeypatch.setattr(svc, "_openai_client", world.llm)
    monkeypatch.setattr(svc, "deadline_enforceable", lambda: True)
    monkeypatch.setitem(wa.app.config, "SECRET_KEY", "file-ask-tests")
    client = wa.app.test_client()

    def login(user_id):
        with client.session_transaction() as sess:
            sess["user_id"] = user_id
            sess["user_data"] = {"id": user_id}

    def post(fid=None, **kwargs):
        if "data" not in kwargs:
            kwargs.setdefault("json", {"question": QUESTION})
        return client.post(f"/api/file/{fid or file_id}/ask", **kwargs)

    return type("App", (), {"wa": wa, "db": db, "client": client, "login": staticmethod(login),
                            "post": staticmethod(post), "file_id": file_id, "old_id": old_id,
                            "large_id": large_id, "world": world})()


def test_the_route_returns_the_locations_as_json(app):
    app.world.llm.content = json.dumps({"found": True, "locations": [{"start": QUOTE_LINE, "end": QUOTE_LINE}]})
    app.login(PREMIUM)

    response = app.post()

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "found": True,
                                   "locations": [{"start": QUOTE_LINE, "end": QUOTE_LINE}]}
    assert [name for name, _severity, _fields in app.world.events] == [svc.EVENT]


def test_the_route_answers_not_found_without_a_retry_field(app):
    app.login(PREMIUM)

    response = app.post()

    assert (response.status_code, response.get_json()) == (200, {"ok": True, "found": False})


def test_an_admin_who_is_not_premium_may_ask(app):
    app.login(ADMIN)
    app.db.code_snippets.insert_one({"_id": ObjectId("6a1b2c3d4e5f60718293a4b5"), "user_id": ADMIN,
                                     "file_name": "a.md", "code": "x"})

    assert app.post("6a1b2c3d4e5f60718293a4b5").status_code == 200


def test_a_user_who_is_not_premium_is_refused_with_json_before_any_work(app):
    """בדיקה על הערכים האמיתיים, וסירוב ב-JSON — לא ``premium_or_admin_required``, שמחזיר עמוד שגיאה."""
    app.login(REGULAR)

    response = app.post()

    assert response.status_code == 403
    assert response.get_json() == {"ok": False, "error": "not_premium", "retry": False}
    assert app.world.llm.calls == [] and app.world.events == []


def test_an_anonymous_request_gets_401_json(app):
    response = app.post()

    assert response.status_code == 401 and response.is_json


def test_the_route_reads_the_text_the_view_shows_for_an_old_version_and_a_large_file(app):
    """גרסה ישנה — בדיוק כמו שהיא מוצגת (``/md/<id>`` של הגרסה), וקובץ של ``large_files`` — מ-``content``."""
    app.login(PREMIUM)
    sent = []
    app.world.llm.answer_for = lambda text: (sent.append(text), json.dumps({"found": False}))[1]

    assert app.post(app.old_id).status_code == 200
    assert app.post(app.large_id).status_code == 200

    assert "2: יעד ישן" in sent[0] and "התקרה" not in sent[0]
    assert "2: יעד גדול" in sent[1]


def test_a_file_of_another_user_is_not_found(app):
    app.login(PREMIUM)
    other = ObjectId()
    app.db.code_snippets.insert_one({"_id": other, "user_id": 99, "file_name": "x.md", "code": "x"})

    response = app.post(other)

    assert (response.status_code, response.get_json()["error"], response.get_json()["retry"]) == (
        404, "file_not_found", False)
    assert app.world.llm.calls == []


@pytest.mark.parametrize("fid", ["not-an-id", "6a1b2c3d4e5f60718293a4b5"])
def test_an_id_that_is_not_a_file_is_not_found(app, fid):
    app.login(PREMIUM)

    assert app.post(fid).get_json()["error"] == "file_not_found"


def test_a_database_failure_is_not_answered_as_file_not_found(app, monkeypatch):
    """``_get_user_any_file_by_id`` בולעת כשל של המסד ועונה "לא נמצא". הראוט קורא דרך ``_find_user_any_file_by_id``,
    ולכן מסד שלא זמין הוא ``database_unavailable`` — עם ניסיון חוזר — ולא "הקובץ לא נמצא" על קובץ שקיים."""
    class _Down:
        def find_one(self, *args, **kwargs):
            raise ServerSelectionTimeoutError("no primary available")

    app.db.c["code_snippets"] = _Down()
    app.login(PREMIUM)

    response = app.post()

    assert (response.status_code, response.get_json()["error"], response.get_json()["retry"]) == (
        503, "database_unavailable", True)


@pytest.mark.parametrize(
    "request_kwargs,status,error",
    [
        ({"data": "question=x", "content_type": "application/x-www-form-urlencoded"}, 415, "json_required"),
        ({"data": "[1]", "content_type": "application/json"}, 400, "invalid_json"),
        ({"json": {}}, 400, "invalid_question"),
        ({"json": {"question": " "}}, 400, "empty_question"),
    ],
)
def test_the_route_refuses_bad_input_with_json_and_no_retry(app, request_kwargs, status, error):
    app.login(PREMIUM)

    response = app.post(**request_kwargs)

    assert (response.status_code, response.get_json()["error"], response.get_json()["retry"]) == (status, error, False)
    assert app.world.llm.calls == []


def test_the_route_answers_503_without_a_database(app, monkeypatch):
    monkeypatch.setattr(app.wa, "get_db", lambda: None)
    app.login(PREMIUM)

    response = app.post()

    assert (response.status_code, response.get_json()["error"], response.get_json()["retry"]) == (
        503, "database_unavailable", True)


@pytest.mark.parametrize("setup, body, expected", [
    ("none", {"question": "  "}, (400, "empty_question", False)),
    ("none", {"question": 7}, (400, "invalid_question", False)),
    ("none", {"question": "א" * 1001}, (400, "question_too_long", False)),
    ("unset", None, (503, "ask_not_configured", False)),
    ("partial", None, (503, "ask_misconfigured", False)),
    ("no_gevent", None, (503, "ask_needs_gevent", False)),
], ids=["empty", "not-a-string", "too-long", "no-settings", "partial-settings", "no-gevent"])
def test_with_the_database_in_cooldown_a_request_that_fails_anyway_gets_its_own_code(
        app, monkeypatch, setup, body, expected):
    """**המסד נלקח רק כשהשירות קורא את הקובץ.** כש-``get_db`` מחזיר ``None`` (צינון אחרי כשל חיבור), בקשה שנכשלת ממילא
    — בשאלה, בהגדרות או בתהליך — מקבלת את הקוד שלה, ולא ``database_unavailable``. אלה כל המקרים שהתשובה עליהם השתנתה
    כשבדיקת המסד עברה מהראוט אל ``read_text``: עד אז כולם קיבלו ``database_unavailable``. ומסד לא נשאל בכלל."""
    asked = []
    monkeypatch.setattr(app.wa, "get_db", lambda: asked.append(1))
    if setup == "unset":
        for name in ENV:
            monkeypatch.delenv(name)
    elif setup == "partial":
        monkeypatch.delenv("FILE_ASK_MODEL")
    elif setup == "no_gevent":
        monkeypatch.setattr(svc, "deadline_enforceable", lambda: False)
    app.login(PREMIUM)

    response = app.post(json=body if body is not None else {"question": QUESTION})

    data = response.get_json()
    assert (response.status_code, data["error"], data["retry"]) == expected
    assert asked == []
    assert app.world.llm.calls == []


def test_a_database_in_cooldown_is_reported_as_an_event_like_any_failure(app, monkeypatch):
    """``database_unavailable`` מהצינון עובר עכשיו דרך ``ask``, ולכן נשלח עליו האירוע ``file_ask`` כמו על כל כשל אחר.
    עד שהבדיקה עברה ל-``read_text`` הראוט ענה לפני ``ask``, ובלי אירוע."""
    events = []
    monkeypatch.setattr(svc, "emit_event", lambda name, **fields: events.append((name, fields)))
    monkeypatch.setattr(app.wa, "get_db", lambda: None)
    app.login(PREMIUM)

    app.post()

    assert [(name, fields["outcome"], fields["code"]) for name, fields in events] == [
        ("file_ask", "failed", "database_unavailable")]


def test_a_provider_failure_says_it_is_worth_retrying(app):
    app.world.llm.error = openai.RateLimitError("quota", response=_response(429), body=None)
    app.login(PREMIUM)

    response = app.post()

    assert (response.status_code, response.get_json()["error"], response.get_json()["retry"]) == (
        429, "ask_quota", True)


def test_a_file_over_the_cap_says_the_cap(app, monkeypatch):
    monkeypatch.setattr(svc, "MAX_FILE_BYTES", 10)
    app.login(PREMIUM)

    body = app.post().get_json()

    assert (body["error"], body["max_bytes"], body["retry"]) == ("file_too_large", 10, False)


def test_the_route_is_under_the_global_rate_limit_and_premium_users_are_not_exempt(app):
    """אין מגבלת קצב משלו: המגבלה הגורפת (``default_limits``) חלה עליו, ומשתמש פרימיום אינו פטור ממנה. ``exemption_scope``
    הוא מה שהמגביל שואל על כל בקשה (``flask_limiter/_extension.py``), ולכן הבדיקה לא תלויה באחסון שלו."""
    from flask_limiter import ExemptionScope

    wa = app.wa
    assert wa.limiter is not None
    manager = wa.limiter.limit_manager
    assert manager.default_limits, "אין מגבלה גורפת"
    assert not manager.exemption_scope(wa.app, "api_file_ask", None) & ExemptionScope.DEFAULT
    with wa.app.test_request_context(f"/api/file/{app.file_id}/ask", method="POST"):
        from flask import session
        session["user_id"] = PREMIUM
        assert wa._is_rate_limit_exempt_user() is False
        session["user_id"] = ADMIN
        assert wa._is_rate_limit_exempt_user() is True


def _server_codes():
    """כל הקודים שהשרת יכול להחזיר: ``FileAskError("...")`` בשירות, ``FileReadError("...")`` של הקריאה המשותפת
    (``services/user_file_read.py``, שהשירות מתרגם כמו שהם), הקודים של כשלי הספק, ו-``'error': '...'`` בראוט ובפונקציות
    העזר שלו ב-``webapp/app.py``."""
    import webapp.app as wa

    raised = set(re.findall(r'FileAskError\(\s*"([a-z_]+)"', inspect.getsource(svc)))
    raised |= set(re.findall(r'FileReadError\(\s*"([a-z_]+)"', inspect.getsource(user_file_read)))
    raised |= set(svc.MODEL_FAILURE_CODES.values())
    for helper in (wa.api_file_ask, wa._docs_index_json_body, wa._docs_index_db):
        raised |= set(re.findall(r"'error': '([a-z_]+)'", inspect.getsource(helper)))
    return raised


def test_every_code_that_says_no_retry_is_a_code_the_server_returns():
    """``NO_RETRY_CODES`` היא רשימה של מחרוזות; קוד שנכתב בה בטעות היה הופך בשקט לכשל "שכדאי לנסות שוב". לכן כל קוד
    ברשימה צריך להופיע כקוד שהשרת מחזיר (:func:`_server_codes`)."""
    raised = _server_codes()

    assert svc.NO_RETRY_CODES <= raised, sorted(svc.NO_RETRY_CODES - raised)
    for code in raised - svc.NO_RETRY_CODES:
        assert svc.retry_makes_sense(code), code


def test_every_code_has_a_message_in_the_browser():
    """כל קוד שהשרת מחזיר מוצג עם הסיבה, ולא כ"אין תוצאות" — לכל אחד הודעה ב-``MESSAGES`` של ``md-ask.js``."""
    raised = _server_codes()
    source = MD_ASK_JS.read_text(encoding="utf-8")
    messages = set(re.findall(r"^\s{4}([a-z_0-9]+): '", source, flags=re.M))

    assert raised <= messages, sorted(raised - messages)


def test_the_shared_model_call_keeps_the_label_of_each_feature(world, caplog):
    """שני הפיצ'רים קוראים לאותו ``llm_call.call_model``, והלוג אומר מי נכשל."""
    world.llm.error = openai.APIConnectionError(request=_request())

    with caplog.at_level(logging.WARNING):
        _failed(world)

    assert "file ask: the model call failed: APIConnectionError" in caplog.text
    assert llm_call.KIND_FAILED in svc.MODEL_FAILURE_CODES


# ---------------------------------------------------------------------------
# הכפתור בתצוגת ה-Markdown
# ---------------------------------------------------------------------------


def _page(app, user_id, file_id=None, **params):
    app.login(user_id)
    if user_id == ADMIN:
        app.db.code_snippets.insert_one({"_id": ObjectId("6a1b2c3d4e5f60718293a4c6"), "user_id": ADMIN,
                                         "file_name": "a.md", "code": "x", "programming_language": "markdown"})
        file_id = file_id or "6a1b2c3d4e5f60718293a4c6"
    return app.client.get(f"/md/{file_id or app.file_id}", query_string=params)


def test_the_button_is_shown_to_premium_and_admin_when_the_settings_exist(app):
    assert 'id="mdAskBtn"' in _page(app, PREMIUM).get_data(as_text=True)
    assert 'id="mdAskBtn"' in _page(app, ADMIN).get_data(as_text=True)


def test_the_button_is_not_shown_to_a_regular_user(app):
    app.db.code_snippets.insert_one({"_id": ObjectId("6a1b2c3d4e5f60718293a4d7"), "user_id": REGULAR,
                                     "file_name": "r.md", "code": "x", "programming_language": "markdown"})

    html = _page(app, REGULAR, "6a1b2c3d4e5f60718293a4d7").get_data(as_text=True)

    assert 'id="mdAskBtn"' not in html and "js/md-ask.js" not in html and "css/md-ask.css" not in html


def test_the_button_is_not_shown_without_settings(app, monkeypatch):
    for name in ENV:
        monkeypatch.delenv(name)

    assert 'id="mdAskBtn"' not in _page(app, PREMIUM).get_data(as_text=True)


def test_the_button_is_not_shown_to_an_admin_who_views_as_a_user(app):
    """הערכים האפקטיביים, כמו ``user_is_admin`` של ``inject_globals``: במצב צפייה כמשתמש הכפתור לא מוצג."""
    app.login(ADMIN)
    with app.client.session_transaction() as sess:
        sess[app.wa.IMPERSONATION_SESSION_KEY] = True

    assert 'id="mdAskBtn"' not in _page(app, ADMIN).get_data(as_text=True)


def test_the_button_goes_into_the_etag_so_a_new_premium_user_does_not_get_304(app, monkeypatch):
    """הכפתור מרונדר לתוך ה-HTML ואינו נגזר מהמסמך, ולכן הוא חלק מה-ETag: אחרת משתמש שהפך לפרימיום היה מקבל 304 עם
    העמוד הישן, בלי הכפתור."""
    monkeypatch.setenv("PREMIUM_USER_IDS", "")
    app.login(PREMIUM)
    first = app.client.get(f"/md/{app.file_id}")
    assert 'id="mdAskBtn"' not in first.get_data(as_text=True)
    etag = first.headers["ETag"]
    assert app.client.get(f"/md/{app.file_id}", headers={"If-None-Match": etag}).status_code == 304

    monkeypatch.setenv("PREMIUM_USER_IDS", str(PREMIUM))
    after = app.client.get(f"/md/{app.file_id}", headers={"If-None-Match": etag})

    assert after.status_code == 200 and 'id="mdAskBtn"' in after.get_data(as_text=True)


def test_the_button_is_never_in_the_public_share_view(app):
    from flask import render_template

    with app.wa.app.test_request_context("/share/x?view=md"):
        html = render_template("md_preview.html", user={}, file={"id": "x", "file_name": "a.md", "language": "markdown"},
                               md_code="x", bot_username="x", is_public=True, can_save_shared=False,
                               file_ask_shown=True)

    assert 'id="mdAskBtn"' not in html and "js/md-ask.js" not in html and "css/md-ask.css" not in html


def test_the_page_points_the_button_at_the_route_of_the_file_shown(app):
    html = _page(app, PREMIUM, app.old_id).get_data(as_text=True)

    assert f'data-ask-url="/api/file/{app.old_id}/ask"' in html
