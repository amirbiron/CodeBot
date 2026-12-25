"""הטקסט של "תעשה סדר" לא מגיע ל-Sentry — לא מבקשה שהצליחה ולא מבקשה שנפלה.

**בתהליך נפרד, עם ה-``sentry_sdk.init`` של ``webapp/app.py`` עצמו**: הטסט רק מחליף את ה-transport כדי לאסוף את מה שהיה
נשלח, ודוגם את כל הבקשות במקום 5%. ההגדרות האחרות — גוף הבקשה, המנקה, האינטגרציות שנדלקות לבד (Flask, httpx, OpenAI) —
הן של הייצור. ה-SDK של OpenAI אמיתי, מול שרת מקומי. תהליך נפרד, כי ``init`` אמיתי משאיר אינטגרציות דלוקות עד סוף התהליך
(``tests/_sentry_isolation.py``).

**בקרה:** אותה הרצה בלי כל אחת משתי ההגנות, והטקסט נמצא באירועים. בלעדיה, "הטקסט לא שם" היה נכון גם אם שום אירוע לא נאסף.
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

SCRIPT = r'''
import json, logging, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

mode = sys.argv[1]
SECRET = "SECRETWORD7731"

import sentry_sdk
from sentry_sdk.transport import Transport

sent = []


class Collect(Transport):
    def capture_envelope(self, envelope):
        for item in envelope.items:
            payload = item.get_event() or item.get_transaction_event()
            if payload is not None:
                sent.append((item.type, json.dumps(payload, default=str)))


real_init = sentry_sdk.init


def init(**kwargs):
    kwargs.update(transport=Collect, traces_sample_rate=1.0)
    if mode == "body-control":
        kwargs.pop("max_request_body_size")
    return real_init(**kwargs)


sentry_sdk.init = init

# האתחול ב-webapp/app.py קורא את השדה הזה, והוא לא מוגדר ב-BotConfig: בלי השורה הזאת האתחול נופל, הנפילה נבלעת, ואין מה לבדוק
# (נמדד 25.12.2026). הטסט בודק מה יוצא כש-Sentry דולק, ולכן הוא משלים את השדה.
import config
object.__setattr__(config.config, "ENVIRONMENT", "test")

import webapp.app as wa
from services import editor_tidy_service as svc

assert sentry_sdk.is_initialized(), "Sentry did not start"


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        body = json.dumps({"id": "c", "object": "chat.completion", "created": 0, "model": "m", "choices": [
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "# " + SECRET + " tidy"}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
threading.Thread(target=server.serve_forever, daemon=True).start()
import os
os.environ.update(EDITOR_TIDY_API_KEY="k", EDITOR_TIDY_MODEL="m",
                  EDITOR_TIDY_BASE_URL="http://127.0.0.1:%d/v1" % server.server_address[1])
svc.deadline_enforceable = lambda: True
if mode == "vars-control":
    wa.hide_stack_variables = lambda: None


def tidy():
    client = wa.app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = 1  # אדמין (ADMIN_USER_IDS): בלי מכסה, ולכן בלי מסד
    return client.post("/api/markdown-editor/tidy", json={"text": SECRET + " some text"}).status_code


statuses = [tidy()]


def broken(answer, source):
    raise RuntimeError("a bug in the middle of the request")


svc.parse_document = broken
statuses.append(tidy())
sentry_sdk.flush()
json.dump({"statuses": statuses, "sent": [[kind, SECRET in text, "a bug in the middle" in text, '"vars"' in text]
                                          for kind, text in sent if "markdown_editor_tidy" in text]}, open(sys.argv[2], "w"))
os._exit(0)
'''


def _run(mode, tmp_path):
    script, out = tmp_path / "run.py", tmp_path / "out.json"
    script.write_text(SCRIPT, encoding="utf-8")
    env = {
        **os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONDONTWRITEBYTECODE": "1",
        "SENTRY_DSN": "https://public@sentry.invalid/1", "MONGODB_URL": "mongodb://127.0.0.1:9/x", "BOT_TOKEN": "1:x",
        "ADMIN_USER_IDS": "1", "SECRET_KEY": "test",
    }
    done = subprocess.run([sys.executable, str(script), mode, str(out)], cwd=tmp_path, env=env, capture_output=True,
                          text=True, timeout=50)
    assert out.exists(), done.stderr[-3000:]
    result = json.loads(out.read_text())
    assert result["statuses"] == [200, 500], result
    transactions = [has_text for kind, has_text, _bug, _vars in result["sent"] if kind == "transaction"]
    errors = [(has_text, has_vars) for kind, has_text, bug, has_vars in result["sent"] if kind == "event" and bug]
    # בקרה: שתי הבקשות נדגמו, והתקלה דווחה
    assert len(transactions) == 2 and errors, result
    return transactions, errors


def test_the_text_is_in_no_event(tmp_path):
    transactions, errors = _run("as-is", tmp_path)
    assert transactions == [False, False]
    assert all(entry == (False, False) for entry in errors), errors


def test_without_the_body_setting_the_text_leaves_with_a_request_that_succeeded(tmp_path):
    transactions, _errors = _run("body-control", tmp_path)
    assert transactions == [True, True]


def test_without_hiding_the_variables_the_text_leaves_with_the_error(tmp_path):
    _transactions, errors = _run("vars-control", tmp_path)
    assert any(has_text for has_text, _vars in errors)


def test_an_event_that_cannot_be_cleaned_is_not_sent():
    from webapp.sentry_privacy import without_stack_variables

    event = {"exception": {"values": [{"stacktrace": {"frames": [{"vars": {"a": 1}, "lineno": 3}]}}, {"type": "X"}]},
             "threads": {"values": [{"stacktrace": {"frames": [{"vars": {}}]}}]}, "message": "m"}
    cleaned = without_stack_variables(event, None)
    assert "vars" not in repr(cleaned) and "lineno" in repr(cleaned) and cleaned["message"] == "m"
    assert without_stack_variables({"exception": {"values": [{"stacktrace": {"frames": ["not-a-frame"]}}]}}, None) is None


def test_the_bot_does_not_send_request_bodies_either(monkeypatch):
    import observability

    seen = {}
    monkeypatch.setenv("SENTRY_DSN", "https://public@sentry.invalid/1")
    monkeypatch.setattr(observability, "_SENTRY_INIT_DONE", False)
    monkeypatch.setattr(observability, "_SENTRY_DSN_USED", None)
    monkeypatch.setattr("sentry_sdk.init", lambda **kwargs: seen.update(kwargs))
    observability.init_sentry()
    assert seen["max_request_body_size"] == "never"
