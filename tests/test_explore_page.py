"""עמוד הנחיתה (``/explore``) — מה שהשרת מגיש למבקר בלי סשן, והתצוגה המקדימה של הקישור.

הכתובת הקנונית ו-``og:url`` נבדקות מעצמן על כל עמוד ב-``SITEMAP_ENDPOINTS`` (``tests/test_legacy_host_redirect.py``). תקרת התווים של פתק שכתובה בעמוד מוצמדת עם שאר המקומות שמציגים אותה, ב-``_PROSE_NOTE_CAP`` (``tests/test_note_boards_api.py``). מה שמשותף לעמודים העצמאיים ב-``tests/_standalone_page.py``, ההתנהגות בדפדפן ב-``tests/test_explore_page_browser.py``, והרקע ב-``docs/webapp/explore-page.rst``.
"""

from __future__ import annotations

import json
import unicodedata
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

HEADLINE = "הסשן נגמר.הידע נשאר."


@pytest.fixture
def wa():
    import webapp.app as webapp_app

    return webapp_app


def test_the_page_answers_without_login(wa):
    resp = get(wa, "/explore")

    assert resp.status_code == 200, resp.status_code
    assert resp.mimetype == "text/html"
    assert HEADLINE in parse(resp).visible


@pytest.mark.parametrize("kind", VISITORS)
def test_the_request_never_touches_the_database(wa, monkeypatch, kind):
    check_no_database(wa, monkeypatch, "/explore", kind, ("css/explore.css", "js/explore.js"))


def test_the_page_is_exempt_from_the_default_rate_limit(wa):
    check_exempt_from_the_default_rate_limit(wa, "explore")


def test_the_page_is_in_the_sitemap(wa):
    check_in_the_sitemap(wa, "/explore")


def test_the_page_sends_one_strict_csp_and_needs_nothing_it_forbids(wa):
    check_one_strict_csp(wa, "/explore")


@pytest.mark.parametrize("page", FOOTER_PAGES)
def test_public_pages_link_to_the_page_before_the_about_page(wa, page):
    assert HEADLINE in follow_footer_link(wa, page, "להכיר את CodeKeeper").visible

    texts = [text for _href, text in parse(get(wa, page)).links]
    assert texts.index("להכיר את CodeKeeper") + 1 == texts.index("אודות"), texts


def test_the_page_links_to_this_site_and_keeps_its_own_footer(wa):
    resp = get(wa, "/explore")
    links = parse(resp).links
    with wa.app.test_request_context():
        from flask import url_for

        home, about = url_for("index"), url_for("about")

    assert (home, "CodeKeeper 💫") in links
    # בראש העמוד ובסופו
    assert links.count((home, "לפתוח את CodeKeeper")) == 2
    assert (about, "אודות") in links and (about, "מי בנה את זה") in links
    assert "legal-footer" not in resp.get_data(as_text=True)


def test_link_preview_and_structured_data(wa):
    resp = get(wa, "/explore")
    tags = read_preview_tags(resp.get_data())
    check_preview_image(wa.app.test_client(), tags)
    assert tags["og:title"] == "הסשן נגמר. הידע נשאר."
    assert tags["og:description"] == tags["description"]
    with wa.app.test_request_context():
        # וואטסאפ וטלגרם שומרים את התצוגה לפי הכתובת, ולכן היא לא מתחלפת בכל דיפלוי
        assert tags["og:image"] == wa._webapp_base_url() + wa.static_url_by_content("og/explore.jpg")

    data = json.loads("".join(parse(resp).ld_json))
    assert data["@type"] == "WebPage"
    assert urlsplit(data["url"]).path == "/explore"
    assert data["description"] == tags["description"]


@pytest.mark.parametrize("key", ["og:title", "og:description"])
def test_the_preview_lines_read_from_right_to_left(wa, key):
    """הכיוון של שורה בתצוגה המקדימה נקבע לפי האות החזקה הראשונה, ו-"AI" באמצע שורה שמתחילה באנגלית מפרק אותה. נוסח שמתחיל באנגלית צריך RLM בהתחלה, שגם הוא ``R``."""
    text = read_preview_tags(get(wa, "/explore").get_data())[key]

    first_strong = next(kind for kind in map(unicodedata.bidirectional, text) if kind in ("L", "R", "AL"))
    assert first_strong == "R", text


def test_the_primer_reaches_a_new_session_as_fast_as_the_page_says(wa):
    """העמוד מבטיח שעריכה של הפריימר מגיעה לסשן חדש "עד דקה" אחריה, והעיכוב הוא משך ה-cache שלו (``bugbot-rules/prose-restates-code-fact.md``)."""
    pytest.importorskip("mcp")
    from mcp_server.primer import CACHE_TTL_SECONDS

    assert "עד דקה אחרי העריכה" in parse(get(wa, "/explore")).visible
    assert CACHE_TTL_SECONDS == 60, "משך ה-cache השתנה: לעדכן את המשפט ב-webapp/templates/explore.html"
