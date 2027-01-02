"""הוובאפ שומר את מה שהמשתמש כתב — דרך הטופס, כמו שהדפדפן שולח אותו.

**הטופס נגזר מה-HTML שהשרת מחזיר** (T1): הטסט טוען את ``/edit/<id>``, את
``/upload`` ואת ``/upload/from-repo``, קורא מה-``<form>`` את ``method``, ``enctype``, ``action`` ואת שמות
השדות, ושולח את הערכים שהם מחזיקים — וב-textarea את מה שהמשתמש "הקליד".

**ושולח כמו דפדפן, לא כמו ה-test client.** werkzeug כותב ערך טקסט כמו שהוא
(``stream_encode_multipart`` ב-``werkzeug/test.py``, גרסה 3.1.8). דפדפן לא: לפי
HTML Living Standard, סעיף 4.10.22.8, בכל ערך שאינו קובץ כל LF הופך ל-CRLF לפני
השליחה (נמדד ב-Chromium 141). ``browser_value`` מחיל את הכלל הזה על ערכי
הטקסט, ולא על קבצים — גם התקן לא נוגע בהם.

**מה נבדק:** מה שנשמר באוסף זהה לערך שהיה ב-textarea. קובץ שמעלים נשמר בית
בבית, כולל BOM ו-CRLF. עד ספטמבר 2026 שני המסלולים עברו ``normalize_code``,
שמחק RLM, רצפי escape, newlines בסוף ורווחים בסוף שורה.

מוסכמת הריפו: דמה בעבודת יד, בלי mongomock, בלי ייבוא מ-conftest. תווי
כיווניות כתובים רק כ-escapes (H1).
"""

from __future__ import annotations

import io
from typing import Any, Dict, Optional

import pytest
from bson import ObjectId

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _fake_mongo import FakeDB
from _form_submit import submit_like_a_browser, textarea_api_value

from services import git_mirror_service
from webapp import app as webapp_app

USER_ID = 616
FILE_OID = ObjectId("0123456789abcdef0123abcd")

RLM, ALM, ZWJ = "\u200f", "\u061c", "\u200d"
FAMILY = "\U0001F468" + ZWJ + "\U0001F469" + ZWJ + "\U0001F467"

# (שם הקובץ, מה שהמשתמש הקליד ב-textarea). בלי CR: ערך של textarea לא יכול
# להחזיק CR (נמדד), ולכן אין דרך להקליד אותו — ראו ``textarea_api_value``.
CASES = {
    "rlm_mid_line": ("notes.md", "גרסה" + RLM + " 2.0 יצאה\n"),
    "rlm_line_start": ("notes.md", "שורה ראשונה\n" + RLM + "(1) פריט\n"),
    "alm": ("arabic.md", "العربية" + ALM + " 123\n"),
    "escape_in_python_string": ("marks.py", 'RLM = "\\u200f"\nprint(len(RLM))\n'),
    "regex_escape_range": ("guard.py", 'HIDDEN = re.compile(r"[\\u200b-\\u200f\\u202a-\\u202e]")\n'),
    "one_trailing_newline": ("one.py", "x = 1\n"),
    "three_trailing_newlines": ("three.py", "x = 1\n\n\n"),
    "md_hard_break": ("poem.md", "שורה עם שבירה  \nהשורה הבאה\n"),
    "family_emoji": ("emoji.py", "print('" + FAMILY + "')\n"),
}


def _existing_doc(**overrides) -> Dict[str, Any]:
    doc = {
        "_id": FILE_OID,
        "user_id": USER_ID,
        "file_name": "existing.md",
        "programming_language": "markdown",
        "code": "before\n",
        "description": "",
        "tags": [],
        "version": 1,
        "is_active": True,
    }
    doc.update(overrides)
    return doc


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


def _newest(db, file_name: str) -> Dict[str, Any]:
    docs = [d for d in db["code_snippets"].docs if d.get("file_name") == file_name and d.get("user_id") == USER_ID]
    assert docs, f"{file_name} לא נשמר כלל"
    return max(docs, key=lambda d: int(d.get("version", 0) or 0))


@pytest.mark.parametrize("case", sorted(CASES))
def test_edit_saves_the_textarea_value_as_is(monkeypatch, db, client, case):
    file_name, typed = CASES[case]
    existing = _existing_doc(file_name=file_name)
    db["code_snippets"].insert_one(dict(existing))
    monkeypatch.setattr(
        webapp_app,
        "_get_user_any_file_by_id",
        lambda db_ref, user_id, file_id: (dict(existing), "regular"),
    )

    resp = submit_like_a_browser(client, f"/edit/{FILE_OID}", "editForm", {"code": typed})
    assert resp.status_code in (200, 302), resp.status_code

    saved = _newest(db, file_name)
    assert saved["version"] == 2, "ציפינו לגרסה חדשה"
    assert saved["code"] == textarea_api_value(typed)


@pytest.mark.parametrize("case", sorted(CASES))
def test_upload_saves_the_textarea_value_as_is(db, client, case):
    file_name, typed = CASES[case]
    resp = submit_like_a_browser(client, "/upload", "uploadForm", {"file_name": file_name, "code": typed})
    assert resp.status_code in (200, 302), resp.status_code
    assert _newest(db, file_name)["code"] == textarea_api_value(typed)


def test_an_uploaded_file_is_saved_byte_for_byte(db, client):
    """הקובץ עצמו לא עובר את הקידוד של הטופס, ולכן גם לא את הפענוח — BOM ו-CRLF נשארים."""
    raw = "\ufeff# windows file\r\nx = 1\r\n".encode("utf-8")
    resp = submit_like_a_browser(
        client,
        "/upload",
        "uploadForm",
        {"file_name": "from_disk.py"},
        files={"code_file": (io.BytesIO(raw), "from_disk.py")},
    )
    assert resp.status_code in (200, 302), resp.status_code
    assert _newest(db, "from_disk.py")["code"] == raw.decode("utf-8")


def test_save_on_the_edit_from_repo_page_saves_the_file(monkeypatch, db, client):
    """"ערוך / העתק" בדפדפן הקוד פותח את ``/upload/from-repo``, שמרנדר את אותו טופס עם הקובץ מהריפו.

    עד אוקטובר 2026 לטופס לא היה ``action``, ולכן הדפדפן שלח אותו לכתובת של העמוד —
    ``/upload/from-repo``, שמקבל GET בלבד — ו"שמור" החזיר 405 (נמדד בכרומיום).
    """
    monkeypatch.setenv("ADMIN_USER_IDS", str(USER_ID))  # הראוט לאדמין בלבד

    class _Mirror:
        def get_file_content(self, repo_name: str, file_path: str, ref: str = "HEAD") -> Optional[str]:
            return "x = 1\n"

    # הראוט מייבא את ``get_mirror_service`` מהמודול בזמן הבקשה
    monkeypatch.setattr(git_mirror_service, "get_mirror_service", lambda: _Mirror())

    resp = submit_like_a_browser(client, "/upload/from-repo?path=src/app.py&repo=probe", "uploadForm", {})
    assert resp.status_code in (200, 302), resp.status_code
    assert _newest(db, "app.py")["code"] == "x = 1\n"


def test_whitespace_only_code_is_still_refused(db, client):
    """הבדיקה "יש תוכן" נשענה עד היום על הנרמול. עכשיו היא ``strip`` — והתוכן עצמו לא משתנה."""
    resp = submit_like_a_browser(client, "/upload", "uploadForm", {"file_name": "blank.py", "code": "  \n\t\n"})
    assert resp.status_code == 200
    assert not [d for d in db["code_snippets"].docs if d.get("file_name") == "blank.py"]
    assert "יש להזין תוכן קוד" in resp.get_data(as_text=True)
