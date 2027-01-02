"""התיאור של קובץ בטפסים של הוובאפ — עמוד העריכה ועמוד ההעלאה — כמו שהדפדפן שולח אותם.

שני דברים. **ירידות שורה:** עד ינואר 2027 השדה היה ``input type="text"``, שמוחק אותן, ולכן שמירה של הקוד בלבד
שיטחה תיאור של כמה שורות ואיפסה את ``description_set_at_version``. ``textarea`` שולח אותן כ-CRLF, ובלי פענוח כל
אחת נספרת כשני תווים והתיאור נראה שונה. **התקרה:** תיאור ארוך מ-``FILE_DESCRIPTION_MAX_CHARS`` אינו נשמר ואינו
נחתך. בעריכה הקובץ נשמר והתיאור הקודם נשאר; בהעלאה שום דבר לא נכתב והטופס חוזר עם מה שהוקלד.

הטופס נקרא מה-HTML ונשלח לפי כללי השליחה של HTML (``tests/_form_submit.py``). הדמה היא ``tests/_fake_mongo.py``, ולכן
הקובץ רץ גם ב-CI. "ערוך תיאור" והעריכה המהירה, שכותבים ב-aggregation pipeline — ב-
``tests/test_file_description_quick_update_mongo.py``; התיבה עצמה — ב-``tests/test_file_description_browser.py``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict
from urllib.parse import parse_qs, urlsplit

import pytest
from bson import ObjectId

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _fake_mongo import FakeDB
from _form_submit import FormReader, submit_like_a_browser

from file_description import DESCRIPTION_SET_AT_VERSION_FIELD, FILE_DESCRIPTION_MAX_CHARS
from webapp import app as webapp_app

ROOT = Path(__file__).resolve().parents[1]
USER_ID = 616
FILE_OID = ObjectId("0123456789abcdef0123abcd")
NUMBERS = (f"{FILE_DESCRIPTION_MAX_CHARS + 1:,}", f"{FILE_DESCRIPTION_MAX_CHARS:,}")


def _text(length: int) -> str:
    """עברית, עם שלוש ירידות שורה, באורך הזה בדיוק."""
    lines = "שורה ראשונה\nשורה שנייה\n\n"
    return lines + "א" * (length - len(lines))


AT_CEILING = _text(FILE_DESCRIPTION_MAX_CHARS)
OVER = _text(FILE_DESCRIPTION_MAX_CHARS + 1)
LEGACY = _text(FILE_DESCRIPTION_MAX_CHARS + 500)


@pytest.fixture
def db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(webapp_app, "get_db", lambda: fake)
    return fake


@pytest.fixture
def client(db):
    c = webapp_app.app.test_client()
    with c.session_transaction() as sess:
        sess["user_id"] = USER_ID
        sess["user_data"] = {"id": USER_ID, "first_name": "Test"}
    return c


def _store(db, **overrides) -> Dict[str, Any]:
    doc = {"_id": FILE_OID, "user_id": USER_ID, "file_name": "a.py", "programming_language": "python", "code": "x = 1\n",
           "description": "שורה אחת\nשורה שנייה", DESCRIPTION_SET_AT_VERSION_FIELD: 2, "tags": ["t"], "version": 5,
           "is_active": True, **overrides}
    db["code_snippets"].insert_one(dict(doc))
    return doc


def _newest(db, file_name: str) -> Dict[str, Any]:
    docs = [d for d in db["code_snippets"].docs if d.get("file_name") == file_name]
    assert docs, f"{file_name} לא נשמר כלל"
    return max(docs, key=lambda d: int(d["version"]))


def _edit(client, **typed):
    return submit_like_a_browser(client, f"/edit/{FILE_OID}", "editForm", typed)


def _kept_param(resp):
    return parse_qs(urlsplit(resp.headers["Location"]).query).get(webapp_app.DESCRIPTION_KEPT_PARAM)


# ---------------------------------------------------------------------------
# עמוד העריכה
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("description", ["שורה אחת\nשורה שנייה", AT_CEILING, LEGACY], ids=["short", "ceiling", "legacy_long"])
def test_saving_only_the_code_keeps_the_description_and_its_age(db, client, description):
    _store(db, description=description)
    resp = _edit(client, code="x = 2\n")

    saved = _newest(db, "a.py")
    assert (saved["version"], saved["code"]) == (6, "x = 2\n")
    assert saved["description"] == description
    assert saved[DESCRIPTION_SET_AT_VERSION_FIELD] == 2, "התיאור נחשב שונה, והגיל שלו התאפס"
    assert _kept_param(resp) is None


def test_a_description_at_the_ceiling_is_saved_whole(db, client):
    """הספירה היא של תווים אחרי הפענוח: ב-CRLF הטקסט הזה ארוך מהתקרה בשלושה תווים."""
    _store(db)
    resp = _edit(client, description=AT_CEILING)
    saved = _newest(db, "a.py")
    assert saved["description"] == AT_CEILING
    assert saved[DESCRIPTION_SET_AT_VERSION_FIELD] == 6
    assert _kept_param(resp) is None


@pytest.mark.parametrize("name, language", [("a.py", "python"), ("a.md", "markdown")])
def test_a_longer_description_saves_the_file_and_keeps_the_previous_one(db, client, name, language):
    _store(db, file_name=name, programming_language=language)
    resp = _edit(client, code="# חדש\n", description=OVER)

    saved = _newest(db, name)
    assert (saved["version"], saved["code"]) == (6, "# חדש\n"), "הקוד אבד בגלל התיאור"
    assert saved["description"] == "שורה אחת\nשורה שנייה"
    assert saved[DESCRIPTION_SET_AT_VERSION_FIELD] == 2
    assert resp.status_code == 302
    assert _kept_param(resp) == [str(FILE_DESCRIPTION_MAX_CHARS + 1)]


@pytest.mark.parametrize("name", ["a.py", "a.md"])
def test_the_page_after_the_save_carries_the_hidden_notice(db, client, name):
    """ההודעה מוסתרת ב-HTML, ואינה תלויה בכתובת: העמודים האלה מוגשים מקאש שהמפתח שלו אינו כולל אותה."""
    _store(db, file_name=name, programming_language="markdown" if name.endswith("md") else "python")
    page = "/md" if name.endswith("md") else "/file"
    plain = client.get(f"{page}/{FILE_OID}").get_data(as_text=True)
    asked = client.get(f"{page}/{FILE_OID}?{webapp_app.DESCRIPTION_KEPT_PARAM}=1500").get_data(as_text=True)
    for text in (plain, asked):
        tag = re.search(r"<div[^>]*data-description-kept=[^>]*>", text)
        assert tag and tag.group(0).endswith(" hidden>"), tag
        assert "1,500" not in text
        assert "js/utils/description-field.js" in text


def test_a_legacy_description_moves_to_a_new_name(db, client):
    """שמירה בשם אחר כותבת קובץ אחר, אבל התיאור הארוך הגיע מהקובץ שנערך ולא הוקלד."""
    _store(db, description=LEGACY)
    resp = _edit(client, file_name="b.py")
    assert _newest(db, "b.py")["description"] == LEGACY
    assert _kept_param(resp) is None


def test_a_long_description_over_a_legacy_one_is_still_refused(db, client):
    _store(db, description=LEGACY)
    resp = _edit(client, description=OVER)
    assert _newest(db, "a.py")["description"] == LEGACY
    assert _kept_param(resp) == [str(len(OVER))]


@pytest.fixture
def large(db):
    db["large_files"].insert_one({
        "_id": FILE_OID, "user_id": USER_ID, "file_name": "big.txt", "programming_language": "text", "content": "x\n",
        "description": "שורה אחת\nשורה שנייה", "tags": ["t"], "is_active": True})
    return lambda: db["large_files"].docs[0]


def test_a_large_file_keeps_line_breaks_and_the_ceiling(client, large):
    _edit(client, code="y\n")
    assert (large()["content"], large()["description"]) == ("y\n", "שורה אחת\nשורה שנייה")
    _edit(client, description=AT_CEILING)
    assert large()["description"] == AT_CEILING


def test_a_large_file_with_a_longer_description_is_saved_and_says_so(client, large):
    """אין הפניה, ולכן השרת מציג את ההודעה בעצמו."""
    resp = _edit(client, code="y\n", description=OVER)
    assert (large()["content"], large()["description"]) == ("y\n", "שורה אחת\nשורה שנייה")
    notice = re.search(r'<div[^>]*data-description-kept="[^"]*">(.*?)</div>', resp.get_data(as_text=True), re.S)
    assert notice, "ההודעה מוסתרת או חסרה"
    assert all(number in notice.group(1) for number in NUMBERS), notice.group(1)


# ---------------------------------------------------------------------------
# עמוד ההעלאה
# ---------------------------------------------------------------------------


def _upload(client, **typed):
    return submit_like_a_browser(client, "/upload", "uploadForm", {"file_name": "up.py", "code": "x = 1\n", **typed})


def test_an_upload_keeps_a_description_at_the_ceiling(db, client):
    _upload(client, description=AT_CEILING)
    assert _newest(db, "up.py")["description"] == AT_CEILING


def test_an_upload_with_a_longer_description_writes_nothing_and_returns_the_form(db, client):
    resp = _upload(client, description=OVER, tags="one, two")
    assert resp.status_code == 200
    assert not db["code_snippets"].docs

    html = resp.get_data(as_text=True)
    error = re.search(r'<div class="alert alert-error">(.*?)</div>', html, re.S).group(1)
    assert all(number in error for number in NUMBERS), error
    form = FormReader("uploadForm")
    form.feed(html)
    kept = dict(form.fields)
    assert (kept["description"], kept["code"], kept["file_name"], kept["tags"]) == (OVER, "x = 1\n", "up.py", "one, two")


def test_an_upload_over_an_existing_file_may_repeat_its_long_description(db, client):
    _store(db, file_name="up.py", description=LEGACY)
    _upload(client, description=LEGACY)
    saved = _newest(db, "up.py")
    assert (saved["version"], saved["description"]) == (6, LEGACY)


# ---------------------------------------------------------------------------
# החיווט: שום מקום אינו מקליד את התקרה, והטיוטה מוצאת את השדה
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("template", ["edit_file.html", "upload.html", "view_file.html", "dashboard.html"])
def test_every_page_uses_the_shared_box_and_loads_its_files(template):
    source = (ROOT / "webapp" / "templates" / template).read_text(encoding="utf-8")
    assert "{{ description_field(" in source
    assert "css/description-field.css" in source and "js/utils/description-field.js" in source


@pytest.mark.parametrize("url, form_id", [("/upload", "uploadForm"), (f"/edit/{FILE_OID}", "editForm")])
def test_the_box_takes_the_ceiling_from_the_constant(db, client, url, form_id):
    _store(db)
    html = client.get(url).get_data(as_text=True)
    box = re.search(r"<textarea[^>]*name=\"description\"[^>]*>", html).group(0)
    assert f'maxlength="{FILE_DESCRIPTION_MAX_CHARS}"' in box
    assert f"</span>/{FILE_DESCRIPTION_MAX_CHARS:,}</div>" in html


@pytest.mark.parametrize("url", ["/upload", f"/edit/{FILE_OID}"])
def test_every_field_the_draft_looks_for_is_in_the_page(db, client, url):
    """הטיוטה מחפשת שדות לפי תגית ושם (``formFields``). שדה שהתגית שלו התחלפה נושר ממנה בלי שגיאה."""
    _store(db)
    html = client.get(url).get_data(as_text=True)
    source = (ROOT / "webapp/static/js/utils/editor-page-utils.js").read_text(encoding="utf-8")
    body = source[source.index("function formFields()"):source.index("function collectFormState(")]
    selectors = re.findall(r"""querySelector\('(\w+)\[name="(\w+)"\]'\)""", body)
    assert ("textarea", "description") in selectors and len(selectors) >= 4, selectors
    for tag, name in selectors:
        assert re.search(rf'<{tag}\b[^>]*\bname="{name}"', html), f"אין <{tag} name={name}> ב-{url}"
