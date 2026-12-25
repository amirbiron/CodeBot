"""חזרה לעמוד שממנו שלחו להתחבר: ``/login?next=<נתיב>`` ← הווידג'ט של טלגרם ← ``/auth/telegram`` ← אותו נתיב.

החתימה כאן מחושבת כמו שטלגרם מחשבת אותה — על השדות שלה בלבד (https://core.telegram.org/widgets/login-legacy) — ו-``next``
מתווסף לכתובת כמו שהסקריפט של הווידג'ט מוסיף: השדות של טלגרם באים אחרי מה שכבר היה ב-``data-auth-url``.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import re
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

pytest.importorskip("flask")

import webapp.app as wa
import webapp.routes.auth_routes as auth

BOT_TOKEN = "123456:ABC-test-token"
EDITOR = "/markdown-editor"
DASHBOARD = "/dashboard"

OUTSIDE = [
    "https://evil.example/x",
    "//evil.example/x",
    "///evil.example/x",
    "/\\evil.example",
    "\\\\evil.example",
    "/\t/evil.example",
    "/\n/evil.example",
    "/files\nx",
    "\t//evil.example",
    "javascript:alert(1)",
    "evil.example",
    "",
]


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", BOT_TOKEN)

    def no_db():
        raise RuntimeError("no database in this test")

    monkeypatch.setattr(auth, "_get_db_for_auth", no_db)
    return wa.app.test_client()


def _signed(**overrides) -> dict:
    fields = {"id": "77", "first_name": "דנה", "username": "dana", "auth_date": str(int(time.time())), **overrides}
    lines = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    key = hashlib.sha256(BOT_TOKEN.encode()).digest()
    return {**fields, "hash": hmac.new(key, lines.encode(), hashlib.sha256).hexdigest()}


def _auth_url(client, login_url: str) -> str:
    """הכתובת שעמוד ההתחברות נותן לווידג'ט, כמו שהדפדפן קורא אותה מה-HTML."""
    page = client.get(login_url).get_data(as_text=True)
    return html.unescape(re.search(r'data-auth-url="([^"]*)"', page).group(1))


def _landed_on(client, auth_url: str, fields: dict) -> str:
    joiner = "&" if "?" in auth_url else "?"
    response = client.get(auth_url + joiner + urlencode(fields))
    assert response.status_code == 302, response.get_data(as_text=True)
    return response.headers["Location"]


def test_a_guest_sent_to_log_in_from_the_editor_comes_back_to_it(client):
    auth_url = _auth_url(client, "/login?" + urlencode({"next": EDITOR}))
    assert urlsplit(auth_url).path == "/auth/telegram"
    assert parse_qs(urlsplit(auth_url).query) == {"next": [EDITOR]}
    assert _landed_on(client, auth_url, _signed()) == EDITOR
    with client.session_transaction() as sess:
        assert sess["user_id"] == 77 and sess["user_data"]["first_name"] == "דנה"


def test_the_login_button_of_the_editor_asks_to_come_back_to_the_editor(client, monkeypatch):
    for name in ("API_KEY", "MODEL"):  # בלעדיהם אין בעמוד את הכלי, ולכן גם לא את הכפתור
        monkeypatch.setenv(f"EDITOR_TIDY_{name}", "x")
    page = client.get(EDITOR).get_data(as_text=True)
    link = re.search(r'href="([^"]*)" data-tidy-login', page).group(1)
    assert _landed_on(client, _auth_url(client, html.unescape(link)), _signed()) == EDITOR


def test_without_next_the_login_ends_in_the_dashboard(client):
    assert _auth_url(client, "/login") == "/auth/telegram"
    assert _landed_on(client, "/auth/telegram", _signed()) == DASHBOARD


def test_a_path_with_a_query_and_hebrew_survives_the_way_there_and_back(client):
    target = "/files?q=שלום עולם&page=2"
    assert _landed_on(client, _auth_url(client, "/login?" + urlencode({"next": target})), _signed()) == \
        "/files?q=%D7%A9%D7%9C%D7%95%D7%9D%20%D7%A2%D7%95%D7%9C%D7%9D&page=2"


@pytest.mark.parametrize("target", OUTSIDE)
def test_an_address_outside_the_site_never_becomes_the_landing_page(client, target):
    query = urlencode({"next": target})
    assert _auth_url(client, "/login?" + query) == "/auth/telegram"
    # גם מי שמדלג על עמוד ההתחברות ושולח גולש ישר לכתובת הזאת, עם חתימה תקפה
    assert _landed_on(client, "/auth/telegram?" + query, _signed()) == DASHBOARD


def test_next_does_not_open_the_door_to_a_wrong_signature(client):
    fields = {**_signed(), "first_name": "מישהי אחרת"}
    response = client.get("/auth/telegram?" + urlencode({"next": EDITOR, **fields}))
    assert response.status_code == 401
    with client.session_transaction() as sess:
        assert "user_id" not in sess


def test_the_body_of_a_post_cannot_choose_the_landing_page(client):
    response = client.post("/auth/telegram", json={**_signed(), "next": EDITOR})
    assert response.status_code == 302 and response.headers["Location"] == DASHBOARD


@pytest.mark.parametrize("body", [["a"], "text", 5])
def test_a_body_that_is_not_an_object_is_refused(client, body):
    assert client.post("/auth/telegram", json=body).status_code == 400
