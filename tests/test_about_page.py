"""עמוד האודות (``/about``) — מה שהשרת מגיש למבקר בלי סשן, והעובדות שהעמוד מצהיר עליהן.

הכתובת הקנונית, ``og:url`` והופעת העמוד ב-``sitemap.xml`` נבדקות מעצמן על כל עמוד ב-``SITEMAP_ENDPOINTS`` (``tests/test_legacy_host_redirect.py``, ``tests/test_markdown_editor_page.py``). מה שמשותף לעמודים העצמאיים ב-``tests/_standalone_page.py``, ההתנהגות בדפדפן ב-``tests/test_about_page_browser.py``, והרקע ב-``docs/webapp/about-page.rst``.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import pytest
from _link_preview import check_preview_image, read_preview_tags
from _standalone_page import (
    FOOTER_PAGES,
    VISITORS,
    check_exempt_from_the_default_rate_limit,
    check_in_the_sitemap,
    check_no_database,
    check_one_strict_csp,
    follow_footer_link,
    get,
    parse,
)

pytest.importorskip("flask")


@pytest.fixture
def wa():
    import webapp.app as webapp_app

    return webapp_app


def test_the_page_answers_without_login(wa):
    resp = get(wa, "/about")

    assert resp.status_code == 200, resp.status_code
    assert resp.mimetype == "text/html"
    assert "אמיר חיים בירון" in parse(resp).visible


@pytest.mark.parametrize("kind", VISITORS)
def test_the_request_never_touches_the_database(wa, monkeypatch, kind):
    check_no_database(wa, monkeypatch, "/about", kind, ("css/about.css", "js/about.js"))


def test_the_page_is_exempt_from_the_default_rate_limit(wa):
    check_exempt_from_the_default_rate_limit(wa, "about")


def test_the_page_is_in_the_sitemap(wa):
    check_in_the_sitemap(wa, "/about")


def test_the_page_sends_one_strict_csp_and_needs_nothing_it_forbids(wa):
    assert check_one_strict_csp(wa, "/about").style_attrs == []


def test_the_theme_comes_before_the_stylesheet_that_overrides_it_in_print(wa):
    """כללי ההדפסה ב-``about.css`` דורסים את משתני הערכה רק כשהם נטענים אחריהם — אותה ספציפיות."""
    body = get(wa, "/about").get_data(as_text=True)

    for name, value in wa.get_export_theme(wa.ABOUT_THEME_ID)["variables"].items():
        assert f"{name}: {value};" in body, name
    assert body.index("--bg-primary:") < body.index("css/about.css")


@pytest.mark.parametrize("page", FOOTER_PAGES)
def test_public_pages_link_to_the_about_page(wa, page):
    assert "אמיר חיים בירון" in follow_footer_link(wa, page, "אודות").visible


def test_the_page_leads_back_to_the_site(wa):
    """מי שהגיע מגוגל לא עבר בעמוד הבית. בטלפון השם שבסרגל מוסתר, ולכן גם השורה שמתחת לסלוגן."""
    links = parse(get(wa, "/about")).links
    with wa.app.test_request_context():
        from flask import url_for

        home, editor, privacy = url_for("index"), url_for("markdown_editor"), url_for("privacy_policy")

    assert ("CodeKeeper", home) in [(text, href) for href, text in links]
    assert (home, "לעמוד הבית") in links
    assert (editor, "לעורך ה־Markdown") in links
    # באזור הפרטיות ובתוכן העניינים
    assert [href for href, _text in links].count(privacy) == 2


def test_link_preview_and_structured_data(wa):
    resp = get(wa, "/about")
    tags = read_preview_tags(resp.get_data())
    check_preview_image(wa.app.test_client(), tags)
    assert tags["og:title"] == "אודות CodeKeeper"

    data = json.loads("".join(parse(resp).ld_json))
    assert data["@type"] == "AboutPage"
    assert urlsplit(data["url"]).path == "/about"
    assert data["author"]["name"] == "אמיר חיים בירון"
    # אותו אדם שבנתונים המובנים של עמוד הבית
    home = parse(get(wa, "/"))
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

    stated = re.search(r"(\d+) כלים הזמינים למשתמשים", parse(get(wa, "/about")).visible)
    assert stated and int(stated.group(1)) == len(available), (stated and stated.group(0), len(available))


def test_every_provider_the_page_names_is_in_the_privacy_policy(wa):
    """שני העמודים צריכים לומר אותו דבר על מה שקורה עם המידע. עד 25.12.2026 המדיניות לא הזכירה את Gemini."""
    about = parse(get(wa, "/about")).visible
    policy = parse(get(wa, "/privacy")).visible

    named = [name for name in ("MongoDB Atlas", "Render", "Gemini", "Google", "Anthropic", "PostHog") if name in about]
    assert {"MongoDB Atlas", "Render", "Gemini"} <= set(named)
    assert [name for name in named if name not in policy] == []
