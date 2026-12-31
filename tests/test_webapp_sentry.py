"""מה הוובאפ והבוט שולחים ל-Sentry: שהוא נדלק, ושהפרטים של הגולש והטקסט שלו לא יוצאים.

**בתהליך נפרד, עם ה-``sentry_sdk.init`` של ``webapp/app.py`` עצמו**: הטסט רק מחליף את ה-transport כדי לאסוף את מה שהיה
נשלח, ודוגם את כל הבקשות במקום חלק קטן. ההגדרות האחרות, המנקים והאינטגרציות שנדלקות לבד (Flask, httpx, OpenAI) הן של
הייצור, וה-SDK של OpenAI אמיתי, מול שרת מקומי. גם הלקוח של Redis אמיתי, מול ``tests/helpers/fake_redis_server.py``: בלי
``REDIS_URL`` מגבלת הקצב והקאש עובדים בזיכרון, ומפתח שיוצא ל-Sentry לא נראה בטסט. כך זה עבר כאן עד 31.12.2026. תהליך נפרד,
כי ``init`` אמיתי משאיר אינטגרציות דלוקות עד סוף התהליך (``tests/_sentry_isolation.py``).

**כל סוד הוא מילה אחת שמגיעה לאתר בדרך אחת.** ``test_nothing_private_is_in_any_event`` מחפש את כולן בכל אירוע. ואז אותה
הרצה בלי הגנה אחת בכל פעם, והמילה ששייכת לה נמצאת: בלי הבקרות האלה, "המילה לא שם" היה נכון גם אם הבקשה לא נדגמה בכלל.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("sentry_sdk")

REPO_ROOT = Path(__file__).resolve().parent.parent
HELPERS = REPO_ROOT / "tests" / "helpers"

#: איך המילה מגיעה לאתר ← המילה. הסקריפט קורא אותן מקובץ: Sentry מצרף לכל אירוע שורות מקוד המקור ואת שורת
#: הפקודה (``sys.argv``), ומילה שכתובה באחד מהם הייתה נמצאת באירוע גם בלי דליפה.
SECRETS = {
    "text": "TEXTWORD1",  # הטקסט של "תעשה סדר", בגוף הבקשה
    "provider": "PROVIDERWORD2",  # אותו טקסט, בהודעת שגיאה של ספק המודל
    "bug": "BUGWORD3",  # אותו טקסט, בהודעה של באג באמצע הבקשה
    "local": "LOCALWORD4",  # תוכן של קובץ, במשתנה מקומי בנתיב אחר שנפל
    "query": "QUERYWORD5",  # מה שאחרי ? בכתובת: חיפוש, או חתימת ההתחברות
    "referer": "REFERERWORD6",
    "cookie": "COOKIEWORD7",
    "address": "198.51.100.77",  # בכותרות, ובמפתח של מגבלת הקצב לגולש שלא מחובר, שסריקה של הקאש פוגשת
    "search": "SEARCHWORD8",  # מה שחיפשו, במפתח של הקאש
}

SCRIPT = r'''
import json, os, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

mode, secrets = sys.argv[1], json.load(open(sys.argv[3]))

import fake_redis_server
import sentry_sdk
from sentry_sdk.transport import Transport

fake_redis = fake_redis_server.start()
os.environ["REDIS_URL"] = fake_redis.url
sent = []


class Collect(Transport):
    def capture_envelope(self, envelope):
        for item in envelope.items:
            payload = item.get_event() or item.get_transaction_event()
            if payload is not None:
                sent.append([item.type, json.loads(json.dumps(payload, default=str))])


real_init = sentry_sdk.init


def enable_again(kwargs, name):
    before = kwargs["disabled_integrations"]
    kwargs["disabled_integrations"] = [kind for kind in before if kind.identifier != name]
    assert len(kwargs["disabled_integrations"]) == len(before) - 1, name


def init(**kwargs):
    if mode == "broken-init":
        raise ValueError("bad settings")
    kwargs.update(transport=Collect, traces_sample_rate=1.0)
    if mode == "body":
        kwargs.pop("max_request_body_size")
    if mode == "variables":
        kwargs["include_local_variables"] = True
    if mode == "provider":
        enable_again(kwargs, "openai")
    if mode == "redis":
        enable_again(kwargs, "redis")
    return real_init(**kwargs)


sentry_sdk.init = init
import webapp.app as wa
from cache_manager import cache, cached
from services import editor_tidy_service as svc

started = sentry_sdk.is_initialized()
if mode in ("visitor", "body"):
    wa.without_visitor_details = lambda event: event
if mode in ("message", "provider"):
    wa.hide_request_text = lambda: None

answers = []


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        status, payload = answers.pop(0)
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
threading.Thread(target=server.serve_forever, daemon=True).start()
os.environ.update(EDITOR_TIDY_API_KEY="k", EDITOR_TIDY_MODEL="m",
                  EDITOR_TIDY_BASE_URL="http://127.0.0.1:%d/v1" % server.server_address[1])
svc.deadline_enforceable = lambda: True
HEADERS = {"CF-Connecting-IP": secrets["address"], "X-Forwarded-For": secrets["address"],
           "Referer": "https://x.test/?t=" + secrets["referer"], "User-Agent": "Browser/1"}


def client():
    c = wa.app.test_client()
    with c.session_transaction() as sess:
        sess["user_id"] = 1  # אדמין (ADMIN_USER_IDS): בלי מכסה, ולכן בלי מסד
    c.set_cookie("probe", secrets["cookie"])
    return c


def tidy():
    return client().post("/api/markdown-editor/tidy", json={"text": secrets["text"] + " some text"}, headers=HEADERS).status_code


def choice(content):
    return {"id": "c", "object": "chat.completion", "created": 0, "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}]}


class BugInTheMiddle(RuntimeError):
    pass


class OrdinaryBug(RuntimeError):
    pass


def broken_parse(answer, source):
    raise BugInTheMiddle(secrets["bug"] + " is what the user wrote")


@cached(expire_seconds=60, key_prefix="search_code")
def search(user_id, query):
    return []


def broken_page():
    search(1, secrets["search"])
    cache.clear_stale()  # עובר על כל המפתחות ב-Redis. בייצור הוא רץ גם באמצע בקשה (``predictive_engine.py``)
    file_content = secrets["local"]
    raise OrdinaryBug("the page failed")


answers += [(200, choice("# tidy")), (400, {"error": {"message": "bad input: " + secrets["provider"]}}), (200, choice("# tidy"))]
statuses = [tidy(), tidy()]
real_parse, svc.parse_document = svc.parse_document, broken_parse
statuses.append(tidy())
# לא מחובר: מגבלת הקצב סופרת אותו לפי הכתובת, והמפתח הזה נמצא ב-Redis כשהעמוד הבא סורק אותו
statuses.append(wa.app.test_client().get("/login", headers=HEADERS).status_code)
wa.app.view_functions["privacy_policy"] = broken_page
statuses.append(client().get("/privacy?q=" + secrets["query"], headers=HEADERS).status_code)
statuses.append(client().get("/login?next=/files%3Fq=" + secrets["query"], headers=HEADERS).status_code)
sentry_sdk.flush()
json.dump({"started": started, "statuses": statuses, "sent": sent, "redis": fake_redis.commands}, open(sys.argv[2], "w"))
os._exit(0)
'''


#: אותו דבר לבוט, עם ``init_sentry`` של ``observability.py``: דגימת ביצועים אחת, שורת שגיאה אחת, וחיפוש בקאש לפניה.
BOT_SCRIPT = SCRIPT[:SCRIPT.index("def init(**kwargs):")] + r'''
def init(**kwargs):
    kwargs.update(transport=Collect, traces_sample_rate=1.0)
    if mode == "redis":
        enable_again(kwargs, "redis")
    return real_init(**kwargs)


sentry_sdk.init = init
import logging

import observability
from cache_manager import cached

observability.init_sentry()
started = sentry_sdk.is_initialized()


@cached(expire_seconds=60, key_prefix="search_code")
def search(user_id, query):
    return []


with sentry_sdk.start_transaction(op="command", name="search"):
    search(1, secrets["search"])
    logging.getLogger("bot").error("the command failed")
sentry_sdk.flush()
json.dump({"started": started, "statuses": [], "sent": sent, "redis": fake_redis.commands}, open(sys.argv[2], "w"))
os._exit(0)
'''


def _run(mode, tmp_path, script_text=SCRIPT, statuses=(200, 502, 500, 200, 500, 200)):
    script, out, words = tmp_path / "run.py", tmp_path / "out.json", tmp_path / "words.json"
    script.write_text(script_text, encoding="utf-8")
    words.write_text(json.dumps(SECRETS), encoding="utf-8")
    env = {
        **os.environ, "PYTHONPATH": os.pathsep.join([str(REPO_ROOT), str(HELPERS)]), "PYTHONDONTWRITEBYTECODE": "1",
        "ENVIRONMENT": "staging",
        "SENTRY_DSN": "https://public@sentry.invalid/1", "MONGODB_URL": "mongodb://127.0.0.1:9/x", "BOT_TOKEN": "1:x",
        "ADMIN_USER_IDS": "1", "SECRET_KEY": "test",
    }
    done = subprocess.run([sys.executable, str(script), mode, str(out), str(words)], cwd=tmp_path, env=env, capture_output=True,
                          text=True, timeout=50)
    assert out.exists(), done.stderr[-3000:]
    result = json.loads(out.read_text())
    # בקרה: כל בקשה הגיעה למקום שהיא בודקת
    assert result["statuses"] == list(statuses), result["statuses"]
    # וגם ל-Redis: בלי זה, "המפתח לא באירוע" היה נכון גם כשהקאש ומגבלת הקצב עבדו בזיכרון
    keys = _words_in(result["redis"])
    assert keys == ({"search", "address"} if statuses else {"search"}), result["redis"]
    return result, done.stdout + done.stderr


def _words_in(value):
    text = json.dumps(value, ensure_ascii=False)
    return {name for name, word in SECRETS.items() if word in text}


def _found(result):
    return _words_in(result["sent"])


def _exceptions(result):
    return {value["type"]: value for kind, event in result["sent"] if kind == "event"
            for value in (event.get("exception") or {}).get("values") or []}


def test_nothing_private_is_in_any_event(tmp_path):
    result, _output = _run("as-is", tmp_path)
    assert result["started"], "Sentry לא נדלק"
    assert _found(result) == set()

    kinds = [kind for kind, _event in result["sent"]]
    assert kinds.count("transaction") == 6
    assert {event["environment"] for _kind, event in result["sent"]} == {"staging"}
    # ומה שצריך כדי להבין תקלה כן שם: הסוג, ההודעה, המקום בקוד, והעמוד
    exceptions = _exceptions(result)
    assert {"BugInTheMiddle", "OrdinaryBug"} <= set(exceptions)
    assert exceptions["OrdinaryBug"]["value"] == "the page failed" and "value" not in exceptions["BugInTheMiddle"]
    assert exceptions["OrdinaryBug"]["stacktrace"]["frames"][-1]["function"] == "broken_page"
    pages = [event["request"] for kind, event in result["sent"] if kind == "event"
             and any(v["type"] == "OrdinaryBug" for v in (event.get("exception") or {}).get("values") or [])]
    assert pages and pages[0] == {"url": "http://localhost/privacy", "method": "GET", "headers": {"User-Agent": "Browser/1", "Host": "localhost"}}


@pytest.mark.parametrize("without, leaks", [
    ("variables", {"local", "query"}),  # הכתובת המלאה היא גם במשתנים של Flask
    ("provider", {"provider", "bug"}),  # בלי שתי ההגנות על הודעות: האינטגרציה של OpenAI, והנתיב עצמו
    ("message", {"bug"}),
    ("visitor", {"query", "referer", "address"}),
    ("body", {"text", "query", "referer", "address"}),  # הגוף חסום פעמיים: ב-``init``, ועם שאר פרטי הבקשה
    ("redis", {"search", "address"}),  # המפתחות עצמם: של הקאש, ושל מגבלת הקצב כשהקאש נסרק
])
def test_each_protection_is_what_keeps_its_secret_in(tmp_path, without, leaks):
    result, _output = _run(without, tmp_path)
    assert _found(result) == leaks


@pytest.mark.parametrize("without, leaks", [("as-is", set()), ("redis", {"search"})])
def test_the_bot_does_not_record_redis_commands_either(tmp_path, without, leaks):
    result, _output = _run(without, tmp_path, BOT_SCRIPT, statuses=())
    assert result["started"], "Sentry לא נדלק"
    assert {kind for kind, _event in result["sent"]} == {"event", "transaction"}
    assert _found(result) == leaks


def test_a_failed_start_is_logged_and_the_site_still_works(tmp_path):
    result, output = _run("broken-init", tmp_path)
    assert not result["started"] and result["sent"] == []
    assert "sentry init failed" in output


def test_an_event_that_cannot_be_cleaned_is_not_sent():
    from webapp.sentry_privacy import without_request_text

    event = {"exception": {"values": [{"value": "text", "stacktrace": {"frames": [{"vars": {"a": 1}, "lineno": 3}]}}, {"type": "X"}]},
             "threads": {"values": [{"stacktrace": {"frames": [{"vars": {}}]}}]}, "message": "m"}
    cleaned = without_request_text(event, None)
    assert "vars" not in repr(cleaned) and "'text'" not in repr(cleaned)
    assert "lineno" in repr(cleaned) and cleaned["message"] == "m"
    assert without_request_text({"exception": {"values": [{"stacktrace": {"frames": ["not-a-frame"]}}]}}, None) is None


def test_the_environment_name_comes_from_the_environment(monkeypatch):
    from observability import sentry_environment

    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("ENV", raising=False)
    assert sentry_environment() == "production"
    monkeypatch.setenv("ENV", "dev")
    assert sentry_environment() == "dev"
    monkeypatch.setenv("ENVIRONMENT", "staging")
    assert sentry_environment() == "staging"


def test_the_bot_does_not_send_request_bodies_either(monkeypatch):
    import observability

    seen = {}
    monkeypatch.setenv("SENTRY_DSN", "https://public@sentry.invalid/1")
    monkeypatch.setattr(observability, "_SENTRY_INIT_DONE", False)
    monkeypatch.setattr(observability, "_SENTRY_DSN_USED", None)
    monkeypatch.setattr("sentry_sdk.init", lambda **kwargs: seen.update(kwargs))
    observability.init_sentry()
    assert seen["max_request_body_size"] == "never"
    assert seen["environment"] == observability.sentry_environment()
