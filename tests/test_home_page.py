"""עמוד הבית (``/``): מה מופיע בראש העמוד לכל מבקר, ומה כבר לא מופיע בו.

- **בראש העמוד.** מבקר שלא התחבר מקבל את ההתחברות ואת הבוט. משתמש מחובר מקבל ברכה עם השם שלו, ואת הדשבורד והקבצים. הקישורים נגזרים מה-HTML שנוצר, בתוך האזור שמסומן ב-``data-testid`` של המצב שרונדר — הסרגל העליון מקשר גם הוא לדשבורד ולקבצים, ולכן חיפוש בכל העמוד לא היה מבחין.
- **בלי סטטיסטיקות.** הן ירדו מהעמוד, וגם הקוד שחישב אותן בכל כניסה: ה-route לא קורא ל-``fetch_external_uptime``, והעמוד לא מושך את ``/api/public_stats`` ואת ``/api/uptime``. שני ה-API עצמם נשארו.
- **הקרדיט למפתח** עבר מהמסך לנתונים המובנים: ``author`` ב-JSON-LD.
- **הזהות של המוצר בנתונים המובנים:** ``url`` הוא הכתובת הקנונית של העמוד, ו-``sameAs`` של המוצר ושל ``author`` הם הרשימות שב-``_product_same_as`` וב-``AUTHOR`` כאן. ההסבר — בהערה מעל ה-JSON-LD ב-``index.html``.
- **התצוגה המקדימה של הקישור** (וואטסאפ, טלגרם, לינקדאין): מה שמשותף לכל עמוד עם תמונה — התגיות, התמונה והתקרות של וואטסאפ — ב-``tests/_link_preview.py``; כאן מה שייחודי לעמוד הבית: הכותרת עם RLM, התיאור והכתובת.

הקישור למדיניות הפרטיות בתחתית העמוד נבדק ב-``tests/test_privacy_page.py``.
"""

from __future__ import annotations

import html as html_lib
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

import pytest
from _link_preview import check_preview_image, is_absolute_http_url, read_preview_tags, read_search_head

pytest.importorskip("flask")

_RLM = "\u200f"

#: ``author`` כולו. פרופיל ה-GitHub עוסק במפתח ולא במוצר, ולכן הוא כאן ולא ב-``sameAs`` של המוצר (``_product_same_as``)
AUTHOR = {
    "@type": "Person",
    "name": "אמיר בירון",
    "url": "https://dev-portfolio-clkk.onrender.com/",
    "sameAs": ["https://github.com/amirbiron"],
}


def _product_same_as() -> list[str]:
    """``sameAs`` של המוצר, בסדר שבתבנית — דפים שעוסקים ב-CodeKeeper. הבוט נגזר מ-``BOT_USERNAME_CLEAN``, כמו הכפתור לבוט (``test_guest_gets_login_and_bot_at_the_top``)."""
    from webapp import app as webapp_app

    return [
        "https://github.com/amirbiron/CodeBot",
        "https://github.com/amirbiron/codekeeper-plugin",
        "https://amirbiron.github.io/CodeBot/",
        f"https://t.me/{webapp_app.BOT_USERNAME_CLEAN}",
        "https://www.facebook.com/profile.php?id=61586841806316",
        "https://bulit-ai.com/p/codekeeper-webapp-onrender-com",
        "https://dev-portfolio-clkk.onrender.com/project/codekeeper",
    ]


#: תגיות בלי תגית סגירה ב-HTML — הן אינן פותחות רמה, ובלעדיהן ספירת העומק לא הייתה חוזרת לאפס
_VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class _ActionLinks(HTMLParser):
    """ה-``href`` של כל ``<a>`` בתוך האלמנט שה-``data-testid`` שלו נמסר — כמו שהמבקר רואה ולוחץ."""

    def __init__(self, testid: str) -> None:
        super().__init__()
        self._testid = testid
        self._depth = 0
        self.found = False
        self.hrefs: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self._depth:
            if tag == "a":
                self.hrefs.append(attrs.get("href") or "")
            if tag not in _VOID_TAGS:
                self._depth += 1
        elif attrs.get("data-testid") == self._testid:
            self.found = True
            self._depth = 1

    def handle_startendtag(self, tag, attrs):
        # ``<x />`` נסגרת בעצמה, ולכן אינה פותחת רמה
        if self._depth and tag == "a":
            self.hrefs.append(dict(attrs).get("href") or "")

    def handle_endtag(self, tag):
        if self._depth and tag not in _VOID_TAGS:
            self._depth -= 1


def _actions(html: str, testid: str) -> _ActionLinks:
    parser = _ActionLinks(testid)
    parser.feed(html)
    return parser


def _client():
    from webapp import app as webapp_app

    return webapp_app.app.test_client()


def _home_html(client) -> str:
    resp = client.get("/")
    assert resp.status_code == 200, resp.status_code
    return resp.get_data(as_text=True)


def test_guest_gets_login_and_bot_at_the_top():
    from webapp import app as webapp_app

    html = _home_html(_client())

    guest = _actions(html, "home-actions-guest")
    assert guest.found
    assert guest.hrefs == ["/login", f"https://t.me/{webapp_app.BOT_USERNAME_CLEAN}"]
    assert not _actions(html, "home-actions-member").found


def test_member_gets_greeting_dashboard_and_files_at_the_top(monkeypatch):
    from webapp import app as webapp_app

    monkeypatch.setitem(webapp_app.app.config, "SECRET_KEY", "home-page-tests")
    client = _client()
    with client.session_transaction() as sess:
        sess["user_id"] = 42
        sess["user_data"] = {"id": 42, "first_name": "Dana"}

    html = _home_html(client)

    member = _actions(html, "home-actions-member")
    assert member.found
    assert member.hrefs == ["/dashboard", "/files"]
    assert "שלום Dana! 👋" in html
    assert not _actions(html, "home-actions-guest").found


def test_the_page_neither_computes_nor_fetches_stats(monkeypatch):
    """הדמה **סופרת** קריאות ולא זורקת: הקוד הישן עטף את הקריאה ב-``except Exception``, ודמה שזורקת הייתה נבלעת שם והטסט היה עובר גם עליו."""
    from webapp import app as webapp_app

    calls: list[int] = []
    monkeypatch.setattr(webapp_app, "fetch_external_uptime", lambda: calls.append(1))

    html = _home_html(_client())

    assert calls == []
    assert "/api/public_stats" not in html
    assert "/api/uptime" not in html


def test_structured_data_names_the_author():
    html = _home_html(_client())

    _, data = read_search_head(html)
    assert data["@context"] == "https://schema.org"
    assert data["@type"] == "WebApplication"
    assert data["name"] == "CodeKeeper"
    assert data["author"] == AUTHOR
    # התיאור הוא אותו משפט שמוצג בראש העמוד — מוגדר פעם אחת בתבנית. מוציאים את הבלוק של ה-JSON-LD, כדי שהמשפט יימצא מחוצה לו
    ld_block = re.search(r'<script type="application/ld\+json">.*?</script>', html, re.S).group(0)
    assert data["description"] and data["description"] in html.replace(ld_block, "")


def test_structured_data_points_to_the_canonical_url_and_the_product_pages():
    """``url`` הוא הכתובת הקנונית של העמוד, ו-``sameAs`` של המוצר הוא בדיוק הרשימה שב-``_product_same_as``, באותו סדר.

    הכתובת הקנונית נגזרת כאן מה-HTML ולא נכתבת בטסט, ולכן ``url`` שנכתב קבוע בתבנית (``https://codekeeper.dev/``) נופל: בטסט ``base_url`` הוא הכתובת של ה-client, ולא הדומיין של הפרודקשן.
    """
    html = _home_html(_client())

    canonical, data = read_search_head(html)
    assert is_absolute_http_url(canonical), canonical
    assert data["url"] == canonical, (data["url"], canonical)
    assert data["sameAs"] == _product_same_as(), data["sameAs"]


def test_link_preview_tags_point_to_absolute_urls_and_a_servable_image():
    """מה שוואטסאפ וטלגרם צריכים כדי להציג תמונה, כותרת ותיאור לקישור לעמוד הבית.

    הכללים של כל עמוד עם תמונה — כל תגית פעם אחת ובתחילת ה-HTML, ותמונה שעונה בכתובת מלאה, בגודל ובסוג שהתגיות מצהירות ובתקרות של וואטסאפ — ב-``tests/_link_preview.py``. כאן מה שייחודי לעמוד הבית:

    - ``og:title`` הוא ה-``<title>`` עם RLM בתחילתו, ו-``<title>`` עצמו בלי (ההסבר בהערה שב-``extra_head`` של ``index.html``).
    - ``og:description`` הוא המשפט שבראש העמוד ובנתונים המובנים.
    - ``og:url`` הוא ``/`` בכתובת מלאה.
    """
    client = _client()
    resp = client.get("/")
    assert resp.status_code == 200, resp.status_code
    page = resp.get_data(as_text=True)
    tags = read_preview_tags(resp.get_data())

    title = html_lib.unescape(re.search(r"<title>(.*?)</title>", page, re.S).group(1))
    assert not title.startswith(_RLM)
    assert tags["og:title"] == _RLM + title, (tags["og:title"], title)

    _, ld_json = read_search_head(page)
    # התיאור פותח בעברית, ולכן בלי RLM
    assert tags["og:description"] == tags["description"] == ld_json["description"]

    assert is_absolute_http_url(tags["og:url"]), tags["og:url"]
    og_url = urlsplit(tags["og:url"])
    assert og_url.path == "/" and not og_url.query, tags["og:url"]

    check_preview_image(client, tags)
