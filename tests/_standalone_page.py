"""עמוד ציבורי עצמאי — עמוד שלא יורש מ-``base.html``, ונראה אותו דבר לכל מבקר (``VISITOR_INDEPENDENT_ENDPOINTS`` ב-``webapp/app.py``).

מה שנכון לכל עמוד כזה, במקום אחד: ``tests/test_about_page.py``, ``tests/test_explore_page.py`` ו-``tests/test_topic_doc_page.py`` קוראים לאותן פונקציות, ו-``tests/test_error_pages.py`` משתמש בסוגי המבקרים ובספירת הפניות למסד. מה שייחודי לעמוד נבדק בקובץ שלו. התצוגה המקדימה של הקישור ב-``tests/_link_preview.py``, וההתנהגות בדפדפן בקובצי ``*_browser.py``.
"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from _link_preview import check_preview_image, read_preview_tags

#: סוגי המבקרים ש-:func:`check_no_database` בודק. כל אחד מהם, חוץ מהאורח, מגיע למסד בעמוד רגיל.
VISITORS = ("guest", "logged in", "remember me", "public theme")

#: העמודים שכוללים את הפוטר המשותף, ``webapp/templates/_legal_footer.html``.
FOOTER_PAGES = ("/", "/login", "/markdown-editor", "/privacy")


class Page(HTMLParser):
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


def get(wa, path: str):
    """הבקשה של גולש שהגיע מקישור: client חדש, בלי ``session_transaction``."""
    return wa.app.test_client().get(path)


def parse(resp) -> Page:
    page = Page()
    page.feed(resp.get_data(as_text=True))
    return page


def count_database_calls(wa, monkeypatch) -> list[str]:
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


def visitor(wa, kind: str):
    """client של אחד מ-:data:`VISITORS`."""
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


def check_no_database(wa, monkeypatch, path: str, kind: str, assets: tuple[str, ...]) -> None:
    """העמוד עולה בלי לפנות למסד, וגם הקבצים מהאתר שהדפדפן מבקש בעקבותיו. המשתנה הגלובלי היחיד שהתבנית צריכה, ``static_version``, עדיין מגיע אל ``assets``."""
    calls = count_database_calls(wa, monkeypatch)
    client = visitor(wa, kind)
    resp = client.get(path)

    assert resp.status_code == 200, resp.status_code
    assert calls == []
    body = resp.get_data(as_text=True)
    for asset in assets:
        assert f'{asset}?v={wa._STATIC_VERSION}"' in body, asset
    # אותו client, כי ה-cookies של המבקר נשלחים גם עם הבקשה לקובץ
    requested = sorted(set(re.findall(r'(?:src|href)="(/[^"]+\?v=[^"]+)"', body)))
    assert len(requested) > len(assets), requested
    for url in requested:
        with client.get(url) as file:
            assert file.status_code == 200, (url, file.status_code)
        assert calls == [], url

    # בקרה: אותו מבקר, בעמוד רגיל, כן מגיע למסד — כלומר הספירה עובדת
    visitor(wa, kind).get("/gallery")
    assert bool(calls) is (kind != "guest"), calls


def check_exempt_from_the_default_rate_limit(wa, endpoint: str) -> None:
    """קישור שמתפרסם בקבוצה מביא מבקרים רבים מאחורי אותה כתובת (``bugbot-rules/blanket-policy-silent-block.md`` §7)."""
    from flask_limiter import ExemptionScope

    manager = wa.limiter.limit_manager
    assert manager.exemption_scope(wa.app, endpoint, None) & ExemptionScope.DEFAULT
    # בקרה: endpoint רגיל אינו פטור
    assert not manager.exemption_scope(wa.app, "api_docs_index_status", None) & ExemptionScope.DEFAULT


def check_in_the_sitemap(wa, path: str) -> None:
    """הבדיקות האחרות של ה-sitemap עוברות על ``SITEMAP_ENDPOINTS``, ולכן עמוד שירד מהרשימה לא מפיל אותן."""
    body = get(wa, "/sitemap.xml").get_data(as_text=True)
    assert path in [urlsplit(loc).path for loc in re.findall(r"<loc>([^<]+)</loc>", body)]


def check_one_strict_csp(wa, path: str) -> Page:
    """כותרת CSP אחת, המחמירה, ובעמוד אין סקריפט inline: ``script-src 'self'`` חוסם אותו בלי עקבה בשרת."""
    resp = get(wa, path)

    assert resp.headers.getlist("Content-Security-Policy") == [wa._STANDALONE_PAGE_CSP]
    directives = dict(part.strip().split(" ", 1) for part in wa._STANDALONE_PAGE_CSP.split(";"))
    assert directives["default-src"] == "'none'"
    assert directives["script-src"] == "'self'"
    page = parse(resp)
    assert page.inline_scripts == []
    return page


def check_link_preview(wa, path: str, *, title: str, image: str) -> None:
    """התצוגה המקדימה של עמוד שיש לו תמונת שיתוף משלו (``image``, תחת ``webapp/static/``), והנתונים המובנים שלו."""
    resp = get(wa, path)
    tags = read_preview_tags(resp.get_data())
    check_preview_image(wa.app.test_client(), tags)
    assert tags["og:title"] == title
    assert tags["og:description"] == tags["description"]
    with wa.app.test_request_context():
        # וואטסאפ וטלגרם שומרים את התצוגה לפי הכתובת, ולכן היא לא מתחלפת בכל דיפלוי
        assert tags["og:image"] == wa._webapp_base_url() + wa.static_url_by_content(image)

    data = json.loads("".join(parse(resp).ld_json))
    assert data["@type"] == "WebPage"
    assert urlsplit(data["url"]).path == path
    assert data["description"] == tags["description"]


def follow_footer_link(wa, path: str, text: str) -> Page:
    """העמוד שהקישור ``text`` ב-``path`` מוביל אליו. הולך לפי הכתובת שבקישור ולא לפי נתיב שהטסט מכיר מראש — כך נבדק מה שהמבקר לוחץ עליו."""
    resp = get(wa, path)
    assert resp.status_code == 200, (path, resp.status_code)
    hrefs = [href for href, link_text in parse(resp).links if link_text == text]
    assert hrefs, f"אין קישור {text!r} ב-{path}"
    return parse(get(wa, hrefs[0]))
