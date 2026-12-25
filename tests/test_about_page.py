"""עמוד האודות (``/about``) — מה שהשרת מגיש למבקר בלי סשן, והעובדות שהעמוד מצהיר עליהן.

הכתובת הקנונית, ``og:url`` והופעת העמוד ב-``sitemap.xml`` נבדקות מעצמן על כל עמוד ב-``SITEMAP_ENDPOINTS`` (``tests/test_legacy_host_redirect.py``, ``tests/test_markdown_editor_page.py``). ההתנהגות בדפדפן ב-``tests/test_about_page_browser.py``, והרקע ב-``docs/webapp/about-page.rst``.
"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

import pytest
from _link_preview import check_preview_image, read_preview_tags

pytest.importorskip("flask")

LINK_TEXT = "אודות CodeKeeper"


class _Page(HTMLParser):
    """הטקסט שהמבקר רואה, הקישורים, הסקריפטים וה-JSON-LD."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self.inline_scripts: list[str] = []
        self.ld_json: list[str] = []
        self.style_attrs: list[str] = []
        self.text: list[str] = []
        self._href: str | None = None
        self._link_text: list[str] = []
        self._raw: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("style"):
            self.style_attrs.append(f"{tag}: {a['style']}")
        if tag == "a":
            self._href, self._link_text = a.get("href") or "", []
        elif tag in ("script", "style"):
            target = self.ld_json if a.get("type") == "application/ld+json" else self.inline_scripts
            self._raw = target if tag == "script" and "src" not in a else []

    def handle_data(self, data):
        if self._raw is not None:
            self._raw.append(data)
            return
        self.text.append(data)
        if self._href is not None:
            self._link_text.append(data)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._raw = None
        elif tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._link_text).split())))
            self._href = None

    @property
    def visible(self) -> str:
        return " ".join("".join(self.text).split())


@pytest.fixture
def wa():
    import webapp.app as webapp_app

    return webapp_app


def _get(wa, path="/about"):
    # client חדש, בלי session_transaction — כמו גולש שהגיע מחיפוש
    return wa.app.test_client().get(path)


def _parse(resp) -> _Page:
    parser = _Page()
    parser.feed(resp.get_data(as_text=True))
    return parser


def test_the_page_answers_without_login(wa):
    resp = _get(wa)

    assert resp.status_code == 200, resp.status_code
    assert resp.mimetype == "text/html"
    assert "אמיר חיים בירון" in _parse(resp).visible


@pytest.fixture
def database_calls(wa, monkeypatch):
    """כל פנייה למסד בזמן הבקשה, **נספרת** ולא רק נחסמת: ``inject_globals`` ו-``try_persistent_login`` בולעים חריגות, ולכן ``get_db`` שרק זורק היה משאיר את הטסט ירוק."""
    calls: list[str] = []

    def get_db():
        calls.append("get_db")
        raise RuntimeError("no database in this test")

    def load_shared_theme(*_a, **_k):
        # מוחלף לפני הקאש של הערכה, כדי שערכה שכבר נשמרה בו לא תסתיר את הפנייה. כמו המקור, מחזיר ``None`` בכשל ולא זורק
        calls.append("shared theme")
        return None

    monkeypatch.setattr(wa, "get_db", get_db)
    monkeypatch.setattr(wa, "_load_shared_theme_for_request", load_shared_theme)
    return calls


def _visitor(wa, kind):
    client = wa.app.test_client()
    if kind == "logged in":
        with client.session_transaction() as session:
            session["user_id"] = 7
            session["user_data"] = {"id": 7}
    elif kind == "remember me":
        client.set_cookie(wa.REMEMBER_COOKIE_NAME, "token")
    elif kind == "public theme":
        client.set_cookie("ui_theme", "shared:everforest_dark")
        client.set_cookie("ui_theme_scope", "device")
    return client


@pytest.mark.parametrize("kind", ["guest", "logged in", "remember me", "public theme"])
def test_the_request_never_touches_the_database(wa, database_calls, kind):
    resp = _visitor(wa, kind).get("/about")

    assert resp.status_code == 200, resp.status_code
    assert database_calls == []
    # המשתנה הגלובלי היחיד שהתבנית צריכה עדיין מגיע
    assert f"css/about.css?v={wa._STATIC_VERSION}\"" in resp.get_data(as_text=True)

    # בקרה: אותו מבקר, בעמוד רגיל, כן מגיע למסד — כלומר הספירה עובדת
    _visitor(wa, kind).get("/gallery")
    assert bool(database_calls) is (kind != "guest"), database_calls


def test_the_page_is_exempt_from_the_default_rate_limit(wa):
    """קישור שמתפרסם בקבוצה מביא מבקרים רבים מאחורי אותה כתובת (``bugbot-rules/blanket-policy-silent-block.md`` §7)."""
    from flask_limiter import ExemptionScope

    manager = wa.limiter.limit_manager
    assert manager.exemption_scope(wa.app, "about", None) & ExemptionScope.DEFAULT
    # בקרה: endpoint רגיל אינו פטור
    assert not manager.exemption_scope(wa.app, "api_docs_index_status", None) & ExemptionScope.DEFAULT


def test_the_page_is_in_the_sitemap(wa):
    """הבדיקות האחרות של ה-sitemap עוברות על ``SITEMAP_ENDPOINTS``, ולכן עמוד שירד מהרשימה לא מפיל אותן."""
    body = _get(wa, "/sitemap.xml").get_data(as_text=True)
    paths = [urlsplit(loc).path for loc in re.findall(r"<loc>([^<]+)</loc>", body)]

    assert "/about" in paths


def test_the_page_sends_one_strict_csp_and_needs_nothing_it_forbids(wa):
    resp = _get(wa)

    assert resp.headers.getlist("Content-Security-Policy") == [wa._ABOUT_PAGE_CSP]
    directives = dict(part.strip().split(" ", 1) for part in wa._ABOUT_PAGE_CSP.split(";"))
    assert directives["default-src"] == "'none'"
    assert directives["script-src"] == "'self'"
    page = _parse(resp)
    # ``script-src 'self'`` חוסם כל סקריפט inline, בלי עקבה בשרת
    assert page.inline_scripts == []
    assert page.style_attrs == []


def test_the_theme_comes_before_the_stylesheet_that_overrides_it_in_print(wa):
    """כללי ההדפסה ב-``about.css`` דורסים את משתני הערכה רק כשהם נטענים אחריהם — אותה ספציפיות."""
    body = _get(wa).get_data(as_text=True)

    for name, value in wa.get_export_theme(wa.ABOUT_THEME_ID)["variables"].items():
        assert f"{name}: {value};" in body, name
    assert body.index("--bg-primary:") < body.index("css/about.css")


@pytest.mark.parametrize("page", ["/", "/login", "/markdown-editor", "/privacy"])
def test_public_pages_link_to_the_about_page(wa, page):
    resp = _get(wa, page)
    assert resp.status_code == 200, (page, resp.status_code)
    hrefs = [href for href, text in _parse(resp).links if text == LINK_TEXT]
    assert hrefs, f"אין קישור {LINK_TEXT!r} ב-{page}"

    # הקישור שבעמוד, ולא נתיב שהטסט מכיר מראש — כך נבדק מה שהמבקר לוחץ עליו
    assert "אמיר חיים בירון" in _parse(_get(wa, hrefs[0])).visible


def test_the_page_leads_back_to_the_site(wa):
    """מי שהגיע מגוגל לא עבר בעמוד הבית. בטלפון השם שבסרגל מוסתר, ולכן גם השורה שמתחת לסלוגן."""
    links = _parse(_get(wa)).links
    with wa.app.test_request_context():
        from flask import url_for

        home, editor, privacy = url_for("index"), url_for("markdown_editor"), url_for("privacy_policy")

    assert ("CodeKeeper", home) in [(text, href) for href, text in links]
    assert (home, "לעמוד הבית") in links
    assert (editor, "לעורך ה־Markdown") in links
    # באזור הפרטיות ובתוכן העניינים
    assert [href for href, _text in links].count(privacy) == 2


def test_link_preview_and_structured_data(wa):
    resp = _get(wa)
    body = resp.get_data(as_text=True)
    tags = read_preview_tags(resp.get_data())
    check_preview_image(wa.app.test_client(), tags)
    assert tags["og:title"] == LINK_TEXT

    page = _Page()
    page.feed(body)
    data = json.loads("".join(page.ld_json))
    assert data["@type"] == "AboutPage"
    assert urlsplit(data["url"]).path == "/about"
    assert data["author"]["name"] == "אמיר חיים בירון"
    # אותו אדם שבנתונים המובנים של עמוד הבית
    home = _parse(_get(wa, "/"))
    assert json.loads("".join(home.ld_json))["author"]["name"] == data["author"]["alternateName"]


# ---------------------------------------------------------------------------
# העובדות שהעמוד מצהיר עליהן
# ---------------------------------------------------------------------------


def test_the_tool_count_is_what_a_regular_user_gets(wa):
    """כלי שנוסף לשרת משנה את המספר בלי שאיש נגע בעמוד (``bugbot-rules/prose-restates-code-fact.md``)."""
    pytest.importorskip("mcp")
    from mcp_server import server
    from test_mcp_server_build import _FakeBackend, _FakeRepoBackend

    tools = server.build_mcp(_FakeBackend(), repo_backend=_FakeRepoBackend())._tool_manager.list_tools()
    # כלי שרק תצוגה מפעילה מוסתר מהמודל (``note_view.app_tool_meta``), ולכן אינו כלי של המשתמש
    app_only = {t.name for t in tools if ((t.meta or {}).get("ui") or {}).get("visibility") == ["app"]}
    assert app_only and server._ADMIN_TOOLS <= {t.name for t in tools}
    available = {t.name for t in tools} - server._ADMIN_TOOLS - app_only

    stated = re.search(r"(\d+) כלים הזמינים למשתמשים", _parse(_get(wa)).visible)
    assert stated and int(stated.group(1)) == len(available), (stated and stated.group(0), len(available))


def test_every_provider_the_page_names_is_in_the_privacy_policy(wa):
    """שני העמודים צריכים לומר אותו דבר על מה שקורה עם המידע. עד 25.12.2026 המדיניות לא הזכירה את Gemini."""
    about = _parse(_get(wa)).visible
    policy = _parse(_get(wa, "/privacy")).visible

    named = [name for name in ("MongoDB Atlas", "Render", "Gemini", "Google", "Anthropic", "PostHog") if name in about]
    assert {"MongoDB Atlas", "Render", "Gemini"} <= set(named)
    assert [name for name in named if name not in policy] == []
