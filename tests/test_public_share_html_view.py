"""תצוגת הדפדפן של קובץ HTML ששותף — ``/share/<id>?view=html`` והמסגרת שלה, ``/share/<id>/raw_html``.

**מה נבדק כאן, ומה בדפדפן.** כאן — מה השרת שולח: אילו עמודים קיימים לאיזה שיתוף, ה-CSP של המסגרת בכל מצב של
"אפשר JS" ו-``Sec-Fetch-Dest``, הכותרות, הספירה של הצפיות, ושכפתורי השיתוף אינם מוצגים לקובץ גדול. מה הדפדפן
**עושה** עם זה — שהסקריפטים של הקובץ רצים בתוך המסגרת ולא בניווט ישיר, ושחלון השיתוף מעתיק את הקישור הנכון — נבדק
ב-``tests/test_share_link_dialog_browser.py``: בדיקת שרת אינה אוכפת CSP.

השיתופים נוצרים דרך הראוט עצמו, עם הגוף שחלון השיתוף שולח (``requestLink`` ב-``webapp/static/js/share-link.js``), כמו
ב-``tests/test_public_share_page_actions.py``. דמה בעבודת יד (``_fake_mongo``).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse

import pytest
from bson import ObjectId

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _fake_mongo import FakeDB

from webapp import app as webapp_app
from webapp import html_preview_frame

OWNER_ID = 7351
FILE_OID = ObjectId("0123456789abcdef0123ab31")
LARGE_OID = ObjectId("0123456789abcdef0123ab32")
PAGE_HTML = "<!doctype html><html><body><p>שלום</p><script>document.body.dataset.ran = '1';</script></body></html>"

CSP_NO_SCRIPTS = html_preview_frame.raw_html_csp(scripts_enabled=False, reporter_nonce=None)
CSP_SCRIPTS = html_preview_frame.raw_html_csp(scripts_enabled=True, reporter_nonce=None)


class _Page(HTMLParser):
    """כל תגית פתיחה עם המאפיינים שלה."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[tuple[str, dict]] = []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    def attrs_of(self, tag):
        return [attrs for t, attrs in self.elements if t == tag]

    def values(self, name):
        return [attrs[name] for _t, attrs in self.elements if attrs.get(name)]


def _parse(resp) -> _Page:
    page = _Page()
    page.feed(resp.get_data(as_text=True))
    return page


@pytest.fixture
def db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(webapp_app, "get_db", lambda: fake)
    return fake


def _client_as(user_id):
    client = webapp_app.app.test_client()
    if user_id is not None:
        with client.session_transaction() as sess:
            sess["user_id"] = user_id
            sess["user_data"] = {"id": user_id, "first_name": "Test"}
    return client


def _seed(db, *, file_name="page.html", language="html", code=PAGE_HTML, oid=FILE_OID):
    db["code_snippets"].insert_one({
        "_id": oid, "user_id": OWNER_ID, "file_name": file_name, "code": code,
        "programming_language": language, "version": 1, "is_active": True,
    })
    return str(oid)


def _share(db, **seed) -> str:
    """שיתוף בדיוק כמו חלון השיתוף, ומחזיר את מזהה השיתוף."""
    resp = _client_as(OWNER_ID).post(f"/api/share/{_seed(db, **seed)}", json={"type": "temporary", "permanent": False})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return urlparse(resp.get_json()["url"]).path.rsplit("/", 1)[-1]


def _views(db, share_id):
    return db["internal_shares"].find_one({"share_id": share_id}).get("views")


# -- ``/share/<id>?view=html`` ------------------------------------------------------------------------------------


@pytest.mark.parametrize("visitor", [None, OWNER_ID + 1], ids=["guest", "member"])
def test_the_browser_view_of_a_shared_html_file_frames_the_public_raw_route(db, visitor):
    share_id = _share(db)

    resp = _client_as(visitor).get(f"/share/{share_id}?view=html")

    assert resp.status_code == 200
    page = _parse(resp)
    frames = page.attrs_of("iframe")
    assert [f["src"] for f in frames] == [f"/share/{share_id}/raw_html"]
    assert frames[0]["sandbox"] == "allow-scripts allow-modals"
    assert f"/share/{share_id}/raw_html" in page.values("href"), "חלון חדש — הכתובת הציבורית"


@pytest.mark.parametrize("visitor", [None, OWNER_ID + 1], ids=["guest", "member"])
def test_every_link_in_the_browser_view_leads_to_a_public_route_that_answers(db, visitor):
    """כמו בתצוגת הקוד הציבורית: ``file.id`` כאן הוא מזהה השיתוף, וכל קישור שנושא אותו צריך נתיב ציבורי."""
    share_id = _share(db)
    client = _client_as(visitor)

    page = _parse(client.get(f"/share/{share_id}?view=html"))

    links = {v for _t, attrs in page.elements for k, v in attrs.items()
             if v and share_id in v and k in {"href", "src", "action", "formaction"}}
    assert links == {f"/share/{share_id}", f"/share/{share_id}/download", f"/share/{share_id}/raw_html"}
    for link in links:
        assert client.get(link).status_code == 200, link


def test_the_public_browser_view_has_no_owner_parts(db):
    """בלי פתקים, בלי סימניות, בלי שיתוף ובלי "חזור" — כל אחד מהם בנוי על מזהה של קובץ."""
    share_id = _share(db)

    resp = _client_as(None).get(f"/share/{share_id}?view=html")

    html = resp.get_data(as_text=True)
    page = _parse(resp)
    scripts = " ".join(page.values("src"))
    assert "sticky-notes.js" not in scripts and "html-preview-notes.js" not in scripts and "share-link.js" not in scripts
    assert 'id="shareLinkModal"' not in html and "data-share-open" not in html
    assert "bookmarks" not in scripts
    surface = [attrs for _t, attrs in page.elements if attrs.get("id") == "htmlPreviewSurface"]
    assert surface and "data-file-id" not in surface[0]
    assert "goBack(event)" not in html


@pytest.mark.parametrize("file_name, language", [("guide.md", "markdown"), ("values.py", "python")])
def test_view_html_on_a_file_that_is_not_html_shows_the_code(db, file_name, language):
    """כמו ``view=md`` על קובץ שאינו Markdown: תצוגת הקוד, בלי מסגרת."""
    share_id = _share(db, file_name=file_name, language=language, code="x = 1\n")

    resp = _client_as(None).get(f"/share/{share_id}?view=html")

    assert resp.status_code == 200
    assert not _parse(resp).attrs_of("iframe")
    assert 'id="rawCode"' in resp.get_data(as_text=True)


# -- ``/share/<id>/raw_html`` -------------------------------------------------------------------------------------


def test_the_raw_route_serves_the_shared_html_as_is_without_scripts(db):
    share_id = _share(db)

    resp = _client_as(None).get(f"/share/{share_id}/raw_html")

    assert resp.status_code == 200
    assert resp.get_data(as_text=True) == PAGE_HTML
    assert resp.mimetype == "text/html"
    assert resp.headers["Content-Security-Policy"] == CSP_NO_SCRIPTS
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["Referrer-Policy"] == "no-referrer"
    assert resp.headers["Cache-Control"] == "no-store"
    assert resp.headers["X-Robots-Tag"] == "noindex, nofollow"
    # אחת בלבד — ``_add_default_csp`` מוסיף מדיניות רק כשהתשובה לא קבעה (שתיים היו נאכפות שתיהן), ו-``_add_nosniff``
    # משתמש ב-``setdefault`` (``docs/security.rst``)
    assert len(resp.headers.getlist("Content-Security-Policy")) == 1
    assert len(resp.headers.getlist("X-Content-Type-Options")) == 1


@pytest.mark.parametrize("query, fetch_dest, expected", [
    ("?allow=scripts", "iframe", CSP_SCRIPTS),       # "אפשר JS" בתוך עמוד השיתוף
    ("?allow=scripts", "document", CSP_NO_SCRIPTS),  # קישור ישיר לכתובת הגולמית
    ("?allow=scripts", None, CSP_NO_SCRIPTS),        # דפדפן שאינו שולח את הכותרת
    ("?allow=scripts", "IFRAME", CSP_NO_SCRIPTS),    # ערך שאינו בדיוק ``iframe``
    ("", "iframe", CSP_NO_SCRIPTS),                   # מסגרת בלי "אפשר JS"
    ("?mode=js", "iframe", CSP_SCRIPTS),              # הכינוי הישן של הפרמטר, כמו ב-``/raw_html``
], ids=["frame-js", "direct-js", "no-header-js", "odd-header-js", "frame-no-js", "frame-mode-js"])
def test_the_files_scripts_run_only_inside_the_share_frame(db, query, fetch_dest, expected):
    """הכרעת המשתמש (דצמבר 2026): ה-JS של קובץ משותף רץ רק בתוך המסגרת של עמוד השיתוף."""
    share_id = _share(db)
    headers = {"Sec-Fetch-Dest": fetch_dest} if fetch_dest else {}

    resp = _client_as(None).get(f"/share/{share_id}/raw_html{query}", headers=headers)

    assert resp.status_code == 200
    assert resp.headers["Content-Security-Policy"] == expected


@pytest.mark.parametrize("file_name, language", [("guide.md", "markdown"), ("notes.txt", "text")])
def test_the_raw_route_refuses_a_share_that_is_not_html(db, file_name, language):
    """טקסט שאינו HTML היה מוגש כ-``text/html`` ומרונדר כדף, בכתובת של האתר."""
    share_id = _share(db, file_name=file_name, language=language, code="<p>not a page</p>")

    assert _client_as(None).get(f"/share/{share_id}/raw_html").status_code == 404


def test_the_raw_route_of_an_expired_or_unknown_share_is_not_found(db):
    db["internal_shares"].insert_one({
        "share_id": "expired0html", "file_name": "page.html", "language": "html", "code": PAGE_HTML,
        "created_at": datetime.now(timezone.utc) - timedelta(days=9),
        "expires_at": datetime.now(timezone.utc) - timedelta(days=2),
    })

    client = _client_as(None)
    assert client.get("/share/expired0html/raw_html").status_code == 404
    assert client.get("/share/nosuchshare1/raw_html").status_code == 404


@pytest.mark.parametrize("language, file_name, raw_status", [
    (7, "page.html", 200),    # שפה שאינה מחרוזת — הסיומת מכריעה
    (None, "page.html", 200),
    (["html"], None, 404),    # בלי שפה תקינה ובלי שם — אינו HTML
], ids=["int-language", "no-language", "list-language-no-name"])
def test_a_share_document_with_odd_fields_is_answered_and_not_a_server_error(db, language, file_name, raw_status):
    """מסמך השיתוף מגיע מהמסד: שדה בטיפוס אחר מצפוי מקבל תשובה, ולא 500 (``resolve_file_language``)."""
    db["internal_shares"].insert_one({"share_id": "oddfields01", "file_name": file_name, "language": language,
                                      "code": PAGE_HTML, "created_at": datetime.now(timezone.utc)})
    client = _client_as(None)

    assert client.get("/share/oddfields01/raw_html").status_code == raw_status
    assert client.get("/share/oddfields01?view=html").status_code == 200
    assert client.get("/share/oddfields01").status_code == 200


def test_a_visit_to_the_browser_view_is_counted_once(db):
    """העמוד סופר את הכניסה; המסגרת — שנטענת ממנו, ושוב בכל הדלקה של "אפשר JS" — לא."""
    share_id = _share(db)
    client = _client_as(None)

    client.get(f"/share/{share_id}?view=html")
    client.get(f"/share/{share_id}/raw_html", headers={"Sec-Fetch-Dest": "iframe"})
    client.get(f"/share/{share_id}/raw_html?allow=scripts", headers={"Sec-Fetch-Dest": "iframe"})

    assert _views(db, share_id) == 1


# -- כפתור 🌐 ושיתוף מהעמודים של הבעלים -------------------------------------------------------------------------


def test_the_owner_browser_view_shares_a_link_that_opens_the_browser_view(db):
    file_id = _seed(db)

    page = _parse(_client_as(OWNER_ID).get(f"/html/{file_id}"))

    dialogs = [attrs for _t, attrs in page.elements if attrs.get("id") == "shareLinkModal"]
    assert len(dialogs) == 1
    assert dialogs[0]["data-share-file-id"] == file_id
    assert dialogs[0]["data-share-view"] == "html"
    assert [t for t, attrs in page.elements if "data-share-open" in attrs] == ["button"]


@pytest.mark.parametrize("path, view", [("/file/{}?nc=1", "code"), ("/md/{}?nc=1", "md")])
def test_the_other_owner_pages_share_their_own_view(db, path, view):
    file_id = _seed(db, file_name="guide.md", language="markdown", code="# כותרת\n")

    page = _parse(_client_as(OWNER_ID).get(path.format(file_id)))

    dialogs = [attrs for _t, attrs in page.elements if attrs.get("id") == "shareLinkModal"]
    assert [d["data-share-view"] for d in dialogs] == [view]
    assert any("data-share-telegram" in attrs for _t, attrs in page.elements)


def _seed_large(db, *, file_name, language):
    db["large_files"].insert_one({
        "_id": LARGE_OID, "user_id": OWNER_ID, "file_name": file_name, "content": "<p>big</p>\n" * 3,
        "programming_language": language, "is_active": True, "file_size": 33, "lines_count": 3,
    })
    return str(LARGE_OID)


@pytest.mark.parametrize("path, file_name, language", [
    ("/html/{}", "big.html", "html"),
    ("/file/{}?nc=1", "big.html", "html"),
    ("/md/{}?nc=1", "big.md", "markdown"),
], ids=["browser-view", "file-page", "markdown-view"])
def test_a_large_file_has_no_share_buttons(db, path, file_name, language):
    """הכרעת המשתמש (דצמבר 2026): ``create_public_share`` משתף רק מ-``code_snippets``, ולכן לקובץ גדול אין כפתור
    שעלול להיכשל. עד אז הכשל העתיק את הכתובת הפרטית של העמוד והודיע "הקישור הועתק!"."""
    file_id = _seed_large(db, file_name=file_name, language=language)

    resp = _client_as(OWNER_ID).get(path.format(file_id))

    assert resp.status_code == 200, resp.status_code
    html = resp.get_data(as_text=True)
    # כל צורה של שיתוף — גם זו שלפני החלון המשותף (``shareLinkModalMd``, ``openShareLinkModal()``, ``fetch`` ל-
    # ``/api/share/`` בתוך העמוד), כדי שהבדיקה תיפול על הקוד שהציג אותה. לא "העתק קישור" לבדו: זה גם ה-title של
    # הקישור לסעיף בתצוגת ה-Markdown ("העתק קישור לסעיף זה"), שאינו שיתוף.
    for marker in ("shareLinkModal", "openShareLinkModal", "shareToTelegram", "data-share-open", "data-share-telegram",
                   'data-menu-action="share"', "שתף בטלגרם", "/api/share/"):
        assert marker not in html, marker


def test_the_share_api_still_refuses_a_large_file(db):
    """הסיבה שהכפתורים מוסתרים — אם ``create_public_share`` ילמד לשתף קובץ גדול, הבדיקה הזו תיפול, והכפתורים יחזרו."""
    file_id = _seed_large(db, file_name="big.html", language="html")

    resp = _client_as(OWNER_ID).post(f"/api/share/{file_id}", json={"type": "temporary", "permanent": False})

    assert resp.status_code == 404
    assert resp.get_json()["ok"] is False


# -- הכללים עצמם ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("args, expected", [
    ({"allow": "scripts"}, True), ({"allow": " JS "}, True), ({"mode": "1"}, True),
    ({}, False), ({"allow": "no"}, False), ({"allow": ["scripts"]}, False),
])
def test_scripts_requested_reads_allow_or_mode(args, expected):
    assert html_preview_frame.scripts_requested(args) is expected
