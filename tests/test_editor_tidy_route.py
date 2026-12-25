"""הנתיבים של "תעשה סדר" (``/api/markdown-editor/tidy`` ו-``/ai-use``), המכסות והעוגייה של אורח — דרך האפליקציה האמיתית.

המסד הוא הדמה המשותפת (``_fake_mongo``), והמודל מדומה: ``world.model_calls`` סופר כמה פעמים קראו לו. מה שרק שרת מבטיח —
הספירה תחת בקשות מקבילות והאינדקס — ב-``tests/test_editor_ai_quota_mongo.py``.
"""

from __future__ import annotations

import itertools
import json
import logging
import re
from datetime import datetime, timedelta, timezone

import pytest
from pymongo.errors import ServerSelectionTimeoutError

pytest.importorskip("flask")

from _fake_mongo import FakeDB  # noqa: E402

from editor_ai_collections import USAGE_COLLECTION  # noqa: E402
from services import editor_ai_quota as quota_module  # noqa: E402
from services import editor_tidy_service as svc  # noqa: E402
from services import llm_call  # noqa: E402
from webapp.visitor_ip import visitor_network  # noqa: E402

TIDY = "/api/markdown-editor/tidy"
USE = "/api/markdown-editor/ai-use"
TEXT = "פגישה עם דנה"
ADMIN, MEMBER = 1, 42
_FORWARDED = itertools.count(1)


class Clock(datetime):
    """``datetime.now`` של הראוט, שהבדיקה מזיזה."""

    current = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.current


class World:
    def __init__(self, wa):
        self.wa = wa
        self.db = FakeDB()
        self.model_calls = 0
        self.answer = llm_call.ModelAnswer("# פגישה עם דנה", "stop")
        self.events = []

    def client(self, user_id=None):
        client = self.wa.app.test_client()
        if user_id is not None:
            with client.session_transaction() as sess:
                sess["user_id"] = user_id
        return client

    def post(self, client, path, body=None, *, ip="198.51.100.1", **kwargs):
        # ``X-Forwarded-For`` אחר בכל בקשה: זה המפתח של המגבלה הגורפת לאורח, וכאן בודקים את המכסות ולא אותה
        n = next(_FORWARDED)
        headers = {"X-Forwarded-For": f"10.{n >> 16 & 255}.{n >> 8 & 255}.{n & 255}"}
        if ip is not None:
            headers["CF-Connecting-IP"] = ip
        return client.post(path, json={} if body is None else body, headers=headers, **kwargs)

    def tidy(self, client, text=TEXT, **kwargs):
        return self.post(client, TIDY, {"text": text}, **kwargs)

    def use(self, client, **kwargs):
        return self.post(client, USE, **kwargs)

    def counters(self):
        return {doc["_id"].split(":", 1)[0] + ":" + doc["_id"].rsplit(":", 1)[1]: doc["count"]
                for doc in self.db[USAGE_COLLECTION].docs}


@pytest.fixture
def world(monkeypatch):
    import webapp.app as wa

    world = World(wa)
    for name in ("API_KEY", "BASE_URL", "MODEL"):
        monkeypatch.setenv(f"EDITOR_TIDY_{name}", "https://llm.example.test/v1" if name == "BASE_URL" else "x")
    monkeypatch.setattr(wa, "get_db", lambda: world.db)
    monkeypatch.setattr(wa, "MONGODB_URL", "mongodb://unused")
    monkeypatch.setattr(wa, "is_admin", lambda uid: uid == ADMIN)
    monkeypatch.setattr(wa, "datetime", Clock)
    monkeypatch.setattr(Clock, "current", datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc))
    monkeypatch.setattr(svc, "deadline_enforceable", lambda: True)
    monkeypatch.setattr(svc, "emit_event", lambda name, **fields: world.events.append((name, fields)))

    def call_model_answer(*_args, **_kwargs):
        world.model_calls += 1
        return world.answer

    monkeypatch.setattr(svc.llm_call, "call_model_answer", call_model_answer)
    return world


def _error(response):
    return response.status_code, response.get_json()["error"]


# ---------------------------------------------------------------------------
# הסידור
# ---------------------------------------------------------------------------


def test_a_guest_gets_the_tidied_text(world):
    response = world.tidy(world.client())
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "unchanged": False, "text": "# פגישה עם דנה"}
    assert response.headers["Cache-Control"] == "no-store"
    # העוגייה נוצרת רק כשנספר שימוש
    assert "editor_ai_uses" not in (response.headers.get("Set-Cookie") or "")


def test_unchanged_comes_back_without_a_text(world):
    world.answer = llm_call.ModelAnswer("NO_CHANGES", "stop")
    assert world.tidy(world.client()).get_json() == {"ok": True, "unchanged": True}


@pytest.mark.parametrize("path", [TIDY, USE])
def test_a_form_from_another_site_is_refused(world, path):
    client = world.client()
    for kwargs in ({"data": {"text": TEXT}}, {"data": json.dumps({"text": TEXT}), "content_type": "text/plain"}):
        assert _error(client.post(path, **kwargs)) == (415, "json_required")
    assert world.model_calls == 0 and world.counters() == {}


def test_a_huge_body_is_refused_before_it_is_parsed(world):
    assert _error(world.tidy(world.client(), "א" * svc.MAX_BODY_BYTES)) == (413, "text_too_long")


@pytest.mark.parametrize("body", [[], "text", 5, None], ids=["list", "string", "number", "null"])
def test_a_body_that_is_not_an_object_is_refused(world, body):
    response = world.client().post(TIDY, data=json.dumps(body), content_type="application/json")
    assert _error(response) == (400, "invalid_request")


def test_the_ceiling_is_in_characters_and_does_not_touch_the_counters(world):
    client = world.client()
    assert world.tidy(client, "😀" * 6000).status_code == 200
    before = world.counters()
    assert _error(world.tidy(client, "😀" * 6001)) == (413, "text_too_long")
    assert world.model_calls == 1 and world.counters() == before


# ---------------------------------------------------------------------------
# המכסה האישית
# ---------------------------------------------------------------------------


def test_a_guest_has_three_uses_and_then_a_refusal_without_a_model_call(world):
    client = world.client()
    left = []
    for _ in range(3):
        assert world.tidy(client).status_code == 200
        left.append(world.use(client).get_json()["quota"]["remaining"])
    assert left == [2, 1, 0]

    response = world.tidy(client)
    assert _error(response) == (429, "daily_quota_reached")
    quota = response.get_json()["quota"]
    assert (quota["limit"], quota["remaining"], quota["guest"]) == (3, 0, True)
    assert world.model_calls == 3
    # אין רשומה של אורח במסד: רק שתי התקרות
    assert world.counters() == {"ip:2026-12-25": 3, "guests:2026-12-25": 3}


def test_a_member_has_five_uses_and_no_guest_ceiling(world):
    client = world.client(MEMBER)
    for left in (4, 3, 2, 1, 0):
        assert world.tidy(client).status_code == 200
        assert world.use(client).get_json()["quota"]["remaining"] == left
    response = world.tidy(client)
    assert _error(response) == (429, "daily_quota_reached") and response.get_json()["quota"]["guest"] is False
    assert world.counters() == {"user:2026-12-25": 5}
    # שימוש נוסף (טאב שני) לא עובר את התקרה
    assert world.use(client).get_json()["quota"]["remaining"] == 0
    assert world.counters() == {"user:2026-12-25": 5}


@pytest.mark.parametrize("user_id", [None, MEMBER], ids=["guest", "member"])
@pytest.mark.parametrize("answer", [
    llm_call.ModelAnswer("# חצי", "length"), llm_call.ModelAnswer(None, None), llm_call.ModelAnswer("NO_CHANGES", "stop"),
], ids=["cut", "empty", "unchanged"])
def test_only_a_reported_use_is_counted(world, user_id, answer):
    """כשל, ``unchanged`` וגם תשובה טובה שלא דווחה (ניתוק, סגירה באמצע) לא מזיזים את המכסה האישית — רק ``ai-use``."""
    client = world.client(user_id)
    world.answer = answer
    for _ in range(4):
        world.tidy(client)
    world.answer = llm_call.ModelAnswer("# טוב", "stop")
    world.tidy(client)
    quota = world.use(client).get_json()["quota"]
    assert quota["remaining"] == quota["limit"] - 1
    # והתקרות של האורחים ספרו כל קריאה, גם את אלה שנכשלו
    assert world.counters().get("guests:2026-12-25") == (5 if user_id is None else None)


def test_a_forged_or_missing_cookie_starts_from_three(world):
    client = world.client()
    for _ in range(3):
        world.use(client)
    cookie = client.get_cookie("editor_ai_uses")
    assert _error(world.tidy(client))[1] == "daily_quota_reached"

    payload, signature = cookie.value.split(".")
    for value in (f"{payload}.{signature[:-2]}xx", "garbage", f"{payload}x.{signature}", ""):
        client.set_cookie("editor_ai_uses", value)
        assert world.tidy(client).status_code == 200, value
    client.delete_cookie("editor_ai_uses")
    assert world.tidy(client).status_code == 200


def test_the_session_signature_is_not_a_quota_signature(world):
    """אותו ``SECRET_KEY`` חותם גם את ה-session. ערך שנחתם שם, גם בצורה הנכונה, לא נחשב כאן."""
    from itsdangerous import URLSafeSerializer

    now = Clock.current
    signed = URLSafeSerializer(world.wa.app.secret_key, salt="cookie-session").dumps({"day": "2026-12-25", "used": 3})
    assert quota_module.guest_quota(signed, world.wa.app.secret_key, now).used == 0


@pytest.mark.parametrize("payload", [
    ["2026-12-25", 3], {"day": "2026-12-25"}, {"day": "2026-12-25", "used": "3"}, {"day": "2026-12-25", "used": True},
    {"day": "2026-12-25", "used": -4}, {"day": "2026-12-24", "used": 3},
], ids=["list", "no-count", "text", "bool", "negative", "yesterday"])
def test_a_signed_cookie_in_another_shape_counts_as_nothing(payload):
    from itsdangerous import URLSafeSerializer

    value = URLSafeSerializer("s", salt=quota_module._GUEST_COOKIE_SALT).dumps(payload)
    assert quota_module.guest_quota(value, "s", Clock.current).used == 0


def test_the_guest_cookie_is_private_to_the_server(world):
    header = world.use(world.client()).headers["Set-Cookie"]
    for attribute in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/", "Max-Age=86400"):
        assert attribute in header, header


def test_every_counter_starts_over_at_israel_midnight(world, monkeypatch):
    monkeypatch.setattr(Clock, "current", datetime(2026, 12, 25, 21, 59, 30, tzinfo=timezone.utc))  # 23:59:30 בישראל
    guest, member = world.client(), world.client(MEMBER)
    for _ in range(3):
        quota = world.use(guest).get_json()["quota"]
    assert quota == {"limit": 3, "remaining": 0, "guest": True, "resets_in": 30}
    for _ in range(5):
        world.use(member)
    assert _error(world.tidy(guest))[1] == _error(world.tidy(member))[1] == "daily_quota_reached"

    monkeypatch.setattr(Clock, "current", Clock.current + timedelta(seconds=30))
    assert world.tidy(guest).status_code == world.tidy(member).status_code == 200


def test_an_admin_has_no_quota_and_no_ceiling(world):
    client = world.client(ADMIN)
    for _ in range(7):
        assert world.tidy(client).status_code == 200
    assert world.use(client).get_json() == {"ok": True, "quota": None}
    assert world.counters() == {}


def test_a_member_whose_session_expired_continues_as_a_guest(world):
    client = world.client(MEMBER)
    world.use(client)
    client.delete_cookie("session")
    assert world.tidy(client).status_code == 200
    assert world.use(client).get_json()["quota"]["guest"] is True


# ---------------------------------------------------------------------------
# התקרות של האורחים
# ---------------------------------------------------------------------------


def test_fresh_cookies_from_one_address_stop_at_fifteen(world):
    codes = [world.tidy(world.client()).status_code for _ in range(17)]
    assert codes == [200] * 15 + [429] * 2 and world.model_calls == 15
    assert _error(world.tidy(world.client())) == (429, "guest_ceiling_reached")
    # כתובת אחרת, ומשתמש מחובר מאותה כתובת, ממשיכים
    assert world.tidy(world.client(), ip="198.51.100.2").status_code == 200
    assert world.tidy(world.client(MEMBER)).status_code == 200
    # הכתובת שנחסמה לא אוכלת מהמונה המשותף
    assert world.counters()["guests:2026-12-25"] == 16


def test_all_guests_together_stop_at_the_shared_ceiling(world, monkeypatch):
    monkeypatch.setattr(quota_module, "GUESTS_DAILY_LIMIT", 4)
    codes = [world.tidy(world.client(), ip=f"198.51.100.{i}").status_code for i in range(6)]
    assert codes == [200] * 4 + [429] * 2 and world.model_calls == 4
    assert world.tidy(world.client(MEMBER)).status_code == 200


def test_the_ceiling_ignores_a_forged_forwarded_address(world):
    """``world.post`` שולח ``X-Forwarded-For`` אחר בכל בקשה — מה שגולש יכול לזייף — והמונה של הכתובת הוא אחד."""
    for _ in range(3):
        world.tidy(world.client())
    assert world.counters()["ip:2026-12-25"] == 3


def test_an_ipv6_home_network_is_one_visitor(world):
    for ip in ("2001:db8:1:2::1", "2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:db8:1:3::1"):
        world.tidy(world.client(), ip=ip)
    assert sorted(d["count"] for d in world.db[USAGE_COLLECTION].docs if d["_id"].startswith("ip:")) == [1, 2]


@pytest.mark.parametrize("raw, network", [
    ("192.0.2.7", "192.0.2.7"), (" 192.0.2.7 ", "192.0.2.7"), ("2001:DB8:1:2::9", "2001:db8:1:2::/64"),
    ("::ffff:192.0.2.7", "192.0.2.7"), ("192.0.2.7, 10.0.0.1", None), ("", None), ("unknown", None), ("192.0.2.777", None),
])
def test_what_identifies_a_visitor(raw, network):
    assert visitor_network({"CF-Connecting-IP": raw}) == network
    assert visitor_network({}) is None


@pytest.mark.parametrize("ip", [None, "not-an-address"], ids=["missing", "invalid"])
def test_without_an_address_only_the_shared_ceiling_counts_and_a_warning_is_logged(world, ip, caplog):
    with caplog.at_level(logging.WARNING):
        codes = [world.tidy(world.client(), ip=ip).status_code for _ in range(16)]
    assert codes == [200] * 16
    assert world.counters() == {"guests:2026-12-25": 16}
    assert "CF-Connecting-IP" in caplog.text and "not-an-address" not in caplog.text


def test_the_address_is_stored_and_logged_nowhere(world, caplog, capsys):
    ip = "203.0.113.77"
    with caplog.at_level(logging.DEBUG):
        world.tidy(world.client(), ip=ip)
        for _ in range(15):
            world.tidy(world.client(), ip=ip)
    today = [d for d in world.db[USAGE_COLLECTION].docs if d["_id"].startswith("ip:")]
    assert len(today) == 1 and re.fullmatch(r"ip:[0-9a-f]{64}:2026-12-25", today[0]["_id"])
    for channel in (repr(world.db[USAGE_COLLECTION].docs), caplog.text, repr(world.events), "".join(capsys.readouterr())):
        assert ip not in channel
    # ואי אפשר לקשר בין הימים: המפתח של מחר אחר
    key = lambda day: quota_module._ip_counter_key(ip, "s", datetime(2026, 12, day, 12, tzinfo=timezone.utc))  # noqa: E731
    assert key(25) != key(26) and key(25) != quota_module._ip_counter_key(ip, "other", Clock.current)


# ---------------------------------------------------------------------------
# המסד לא זמין
# ---------------------------------------------------------------------------


def _database_down(world, monkeypatch, how):
    def down():
        if how == "raises":
            raise ServerSelectionTimeoutError("no server")
        return None

    monkeypatch.setattr(world.wa, "get_db", down)


@pytest.mark.parametrize("how", ["raises", "cooling-down"])
@pytest.mark.parametrize("user_id", [None, MEMBER], ids=["guest", "member"])
def test_without_a_database_there_is_no_model_call(world, monkeypatch, user_id, how):
    _database_down(world, monkeypatch, how)
    assert _error(world.tidy(world.client(user_id))) == (503, "quota_unavailable")
    assert world.model_calls == 0


def test_an_admin_does_not_depend_on_the_counters_at_all(world, monkeypatch):
    _database_down(world, monkeypatch, "raises")
    assert world.tidy(world.client(ADMIN)).status_code == 200


def test_a_use_that_was_not_counted_is_not_reported_as_counted(world, monkeypatch):
    _database_down(world, monkeypatch, "raises")
    assert _error(world.use(world.client(MEMBER))) == (503, "quota_unavailable")
    # של אורח היא בעוגייה, ולא צריכה מסד
    assert world.use(world.client()).get_json()["quota"]["remaining"] == 2


# ---------------------------------------------------------------------------
# העמוד
# ---------------------------------------------------------------------------


def _page(world, user_id=None, client=None):
    response = (client or world.client(user_id)).get("/markdown-editor")
    assert response.status_code == 200
    return response


def _button(html):
    match = re.search(r"<button[^>]*data-tidy-open.*?>", html, re.S)
    return dict(re.findall(r"""data-([a-z-]+)=(?:"([^"]*)"|'[^']*')""", match.group(0))) | {
        "quota": json.loads(re.search(r"data-quota='([^']*)'", match.group(0)).group(1))} if match else None


def test_the_button_carries_the_limits_and_the_quota(world):
    button = _button(_page(world).get_data(as_text=True))
    assert (button["tidy-url"], button["use-url"]) == (TIDY, USE)
    assert button["max-chars"] == str(svc.MAX_TEXT_CHARS) and button["user-limit"] == "5"
    assert button["quota"] == {"limit": 3, "remaining": 3, "guest": True, "resets_in": 10 * 3600}


def test_the_page_shows_what_is_left_and_does_not_count_or_set_a_cookie(world):
    guest, member = world.client(), world.client(MEMBER)
    for client in (guest, member):
        world.use(client)
    before = world.counters()
    page = _page(world, client=guest)
    assert _button(page.get_data(as_text=True))["quota"]["remaining"] == 2
    assert "editor_ai_uses" not in (page.headers.get("Set-Cookie") or "")
    assert _button(_page(world, client=member).get_data(as_text=True))["quota"]["remaining"] == 4
    assert world.counters() == before


def test_an_admin_and_a_page_without_a_database_have_no_number(world, monkeypatch):
    assert _button(_page(world, ADMIN).get_data(as_text=True))["quota"] is None
    _database_down(world, monkeypatch, "raises")
    assert _button(_page(world, MEMBER).get_data(as_text=True))["quota"] is None


def test_without_any_setting_the_tool_is_not_on_the_page(world, monkeypatch):
    for name in ("API_KEY", "BASE_URL", "MODEL"):
        monkeypatch.delenv(f"EDITOR_TIDY_{name}")
    html = _page(world, ADMIN).get_data(as_text=True)
    assert _button(html) is None
    for part in ("editorTidyDialog", "data-editor-restore", "editor-tidy.js", "editor-tidy.css", "agent-dialog.js"):
        assert part not in html
    # וגם לא הסבר על כפתור שאינו בעמוד, ולא אזכור בתיאור ובנתונים המובנים
    for words in ("תעשה סדר", "כלי AI", "בינה מלאכותית", "עריכת AI", "מסודר עם AI"):
        assert words not in html and words not in repr(_structured_data(html)), words


def _structured_data(html):
    """הנתונים המובנים, מפוענחים: ``tojson`` כותב עברית כ-``\\u05d0``, ולכן חיפוש ב-HTML עצמו לא היה מוצא בהם כלום."""
    return json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1))


def test_with_the_tool_the_page_describes_it_everywhere(world):
    html = _page(world).get_data(as_text=True)
    data = _structured_data(html)
    description = re.search(r'<meta name="description" content="([^"]*)">', html).group(1)
    assert data["description"] == description and "כולל כלי AI לארגון וסידור התוכן. ללא צורך בהרשמה" in description
    assert data["featureList"][2:6] == [
        "תמיכה בטקסט משולב בעברית, באנגלית ובקוד",
        "ארגון טקסט חופשי למסמך Markdown באמצעות בינה מלאכותית",
        "שחזור הטקסט המקורי לאחר עריכת AI",
        "הדגשת תחביר בקוד",
    ]
    assert "מטקסט מבולגן למסמך מסודר עם AI" in html


def test_the_tool_is_only_on_the_public_editor():
    """המאקרו של הסרגל משותף לעריכה ולהעלאה, והכפתור מגיע אליו מהעורך הציבורי בלבד."""
    from pathlib import Path

    templates = Path(__file__).resolve().parent.parent / "webapp" / "templates"
    owners = [p.name for p in templates.rglob("*.html") if "data-tidy-open" in p.read_text(encoding="utf-8")]
    assert owners == ["markdown_editor.html"]


def test_the_demo_text_is_over_the_ceiling():
    """הכלי לא צריך לטפל בטקסט ההדגמה, כי הוא נחסם מעצמו בתקרת האורך. הדגמה קצרה יותר הייתה נשלחת למודל."""
    from webapp.markdown_editor import demo_text

    assert len(demo_text()) > svc.MAX_TEXT_CHARS


def test_the_page_does_not_name_the_provider(world):
    html = _page(world).get_data(as_text=True)
    assert "OpenAI" not in html and "openai" not in html
