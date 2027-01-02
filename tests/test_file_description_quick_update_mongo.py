"""``POST /api/file/<id>/quick-update`` על תיאור — "ערוך תיאור" בעמוד הקובץ והעריכה המהירה — מול מונגו אמיתי.

הכתיבה היא aggregation pipeline (``update_file_metadata_in``), והדמה המשותפת אינה מריצה אותו. הטסטים דורשים
``NOTE_FONTS_TEST_MONGO_URI`` (הפיקסצ'ר ``wired_mongo``) ומדולגים בלעדיו, כולל ב-CI. מה שנבדק הוא המסמך שנקרא חזרה
מהמסד, ולא רק התשובה.

הטפסים — ``tests/test_file_description_forms.py``. התיבה בדפדפן — ``tests/test_file_description_browser.py``.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from bson import ObjectId

from file_description import DESCRIPTION_SET_AT_VERSION_FIELD, FILE_DESCRIPTION_MAX_CHARS

pytest.importorskip("flask")

USER_ID = 7
STAMP = datetime(2019, 3, 7, 9, 15, tzinfo=timezone.utc)
AT_CEILING = "שורה\n" + "א" * (FILE_DESCRIPTION_MAX_CHARS - 5)
OVER = AT_CEILING + "א"
LEGACY = "ב" * (FILE_DESCRIPTION_MAX_CHARS + 500)


@pytest.fixture
def client(wired_mongo):
    db = wired_mongo.get_db()
    db.code_snippets.delete_many({})
    db.large_files.delete_many({})
    c = wired_mongo.app.test_client()
    with c.session_transaction() as sess:
        sess["user_id"] = USER_ID
        sess["user_data"] = {"id": USER_ID, "first_name": "בדיקה", "is_admin": False, "is_premium": False}
    return c


@pytest.fixture
def regular(wired_mongo, client):
    def insert(**overrides):
        oid = ObjectId()
        wired_mongo.get_db().code_snippets.insert_one({
            "_id": oid, "user_id": USER_ID, "file_name": "demo.py", "code": "x\n", "programming_language": "python",
            "version": 3, "is_active": True, "created_at": STAMP, "updated_at": STAMP, "description": "ישן",
            DESCRIPTION_SET_AT_VERSION_FIELD: 1, "tags": ["t"], **overrides})
        return oid, lambda: wired_mongo.get_db().code_snippets.find_one({"_id": oid})
    return insert


@pytest.fixture
def large(wired_mongo, client):
    def insert(**overrides):
        oid = ObjectId()
        doc = {"_id": oid, "user_id": USER_ID, "file_name": "big.txt", "content": "x\n", "programming_language": "text",
               "is_active": True, "created_at": STAMP, "updated_at": STAMP, "description": "ישן", "tags": ["t"], **overrides}
        wired_mongo.get_db().large_files.insert_one({k: v for k, v in doc.items() if v is not None})
        return oid, lambda: wired_mongo.get_db().large_files.find_one({"_id": oid})
    return insert


def _post(client, oid, **body):
    return client.post(f"/api/file/{oid}/quick-update", json=body)


@pytest.fixture(params=["regular", "large"])
def either(request):
    return request.getfixturevalue(request.param)


def test_a_description_at_the_ceiling_is_saved_whole(client, either):
    oid, stored = either()
    before = stored()
    resp = _post(client, oid, description=AT_CEILING)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert stored()["description"] == AT_CEILING
    assert before["updated_at"] == STAMP != stored()["updated_at"]


def test_a_longer_description_is_refused_with_the_numbers_and_nothing_moves(client, either):
    oid, stored = either()
    before = stored()
    resp = _post(client, oid, description=OVER)
    assert resp.status_code == 400
    body = resp.get_json()
    assert body["ok"] is False
    assert (body["max_chars"], body["actual_chars"]) == (FILE_DESCRIPTION_MAX_CHARS, FILE_DESCRIPTION_MAX_CHARS + 1)
    assert f"{FILE_DESCRIPTION_MAX_CHARS + 1:,} תווים, והמקסימום הוא {FILE_DESCRIPTION_MAX_CHARS:,}" in body["error"]
    assert stored() == before


def test_a_long_stored_description_can_be_sent_back(client, either):
    oid, stored = either(description=LEGACY)
    assert _post(client, oid, description=LEGACY).status_code == 200
    assert stored()["description"] == LEGACY


def test_clearing_works(client, either):
    oid, stored = either()
    assert _post(client, oid, description="").status_code == 200
    assert stored()["description"] == ""


def test_tags_sent_with_a_longer_description_are_not_written_either(client, regular):
    oid, stored = regular()
    assert _post(client, oid, description=OVER, tags="new").status_code == 400
    assert stored()["tags"] == ["t"]


def test_saving_only_tags_keeps_a_long_stored_description(client, regular):
    oid, stored = regular(description=LEGACY)
    assert _post(client, oid, tags="new").status_code == 200
    assert (stored()["tags"], stored()["description"]) == (["new"], LEGACY)


@pytest.mark.parametrize("value", [7, ["x"], {"a": 1}, False])
def test_a_description_that_is_not_text_is_a_400(client, regular, value):
    """עד ינואר 2027 מספר ורשימה נפלו ב-``strip`` ל-500, ו-``False`` מחק את התיאור."""
    oid, stored = regular()
    assert _post(client, oid, description=value).status_code == 400
    assert stored()["description"] == "ישן"


def test_a_large_file_gets_no_version_stamp(client, large):
    """אין לו גרסאות, ולכן גם לא "באיזו גרסה התיאור נקבע"."""
    oid, stored = large()
    resp = _post(client, oid, description="חדש")
    assert resp.status_code == 200
    assert DESCRIPTION_SET_AT_VERSION_FIELD not in stored()
    assert DESCRIPTION_SET_AT_VERSION_FIELD not in resp.get_json()["updated_fields"]


def test_an_old_large_file_without_is_active_is_found(client, large):
    """עמוד הקובץ פותח אותו (``{"$ne": False}``), ולכן גם "ערוך תיאור" בו חייב לעבוד."""
    oid, stored = large(is_active=None)
    assert "is_active" not in stored()
    assert client.get(f"/file/{oid}").status_code == 200
    assert _post(client, oid, description="חדש").status_code == 200
    assert stored()["description"] == "חדש"


@pytest.mark.parametrize("overrides", [{"is_active": False}, {"user_id": USER_ID + 1}], ids=["deleted", "another_user"])
def test_a_large_file_that_is_not_open_to_the_user_is_not_found(client, large, overrides):
    oid, stored = large(**overrides)
    assert _post(client, oid, description="חדש").status_code == 404
    assert stored()["description"] == "ישן"


def test_the_quick_edit_list_hands_over_the_whole_description(wired_mongo, client, regular):
    """הערך הזה הוא מה שהחלון נפתח איתו. עד ינואר 2027 נמסרו 100 תווים, והם נשמרו במקום התיאור."""
    regular(description=AT_CEILING, tags=[])
    listed = wired_mongo._build_files_need_attention(wired_mongo.get_db(), USER_ID)
    assert [item["description"] for item in listed["missing_metadata"]] == [AT_CEILING]
