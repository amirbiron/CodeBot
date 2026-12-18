"""``POST /api/search/global`` עונה על מה שנשאל: תוצאות, "לא נמצאו תוצאות", או שגיאה — ולא חיפוש אחר.

**הבאג.** ``_safe_search`` ב-``webapp/app.py`` עבר לחיפוש ``$text`` של מונגו בכל פעם שהמנוע החזיר רשימה
ריקה — וגם כשהמנוע נכשל, כי ``search`` הפך כשל לרשימה ריקה. ``$text`` מחבר מילים ב-OR ומחפש גם בשם, בתיאור
ובתגיות, ולכן "תוכן" שלא מצא את המחרוזת המדויקת הציג קבצים עם חלק מהמילים, בלי לומר את זה. הגיבוי נמחק:
ריק הוא "לא נמצאו תוצאות" (עם הצעה לחפש כל מילה בנפרד, כשזה יחפש משהו אחר), כשל הוא שגיאה, וסוג שלא
זמין בשרת אומר שהוא לא זמין.

הבדיקות עוברות דרך ה-API, כמו הדפדפן, עם המנוע האמיתי ומסד מדומה. ``get_db`` של הוובאפ מוחלף בדמה
שנופלת אם מישהו מריץ עליה אגרגציה — זה מה שהגיבוי עשה.
"""

from __future__ import annotations

import pytest

import search_engine as se

USER_ID = 4242

FILES = {
    "a.py": "def get():\n    return user\n",
    "b.py": "x = 'get user here'\n",
}


def _doc(name):
    now = se.datetime.now(se.timezone.utc)
    return {"file_name": name, "code": FILES[name], "programming_language": "python", "tags": [],
            "created_at": now, "updated_at": now, "version": 1}


class _EngineDB:
    def __init__(self):
        self.down = False

    def get_user_files(self, user_id, limit=50, *, skip=0, projection=None, raise_on_error=False):
        if self.down:
            raise RuntimeError("database down")
        return [] if skip else [_doc(n) for n in FILES]

    def get_latest_versions_by_names(self, user_id, names, projection=None):
        return {n: _doc(n) for n in names if n in FILES}


class _NoFallbackCollection:
    """``code_snippets`` של הוובאפ: ``find_one`` לקישור של כרטיס, ו-``aggregate`` אסור — זה היה הגיבוי."""

    def __init__(self):
        self.aggregated = []

    def aggregate(self, pipeline, **kwargs):
        self.aggregated.append(pipeline)
        return iter([{"file_name": "fallback.py", "code": "get", "version": 1}])

    def find_one(self, *args, **kwargs):
        return None


class _WebDB:
    def __init__(self):
        self.code_snippets = _NoFallbackCollection()


@pytest.fixture
def api(monkeypatch):
    import webapp.app as wa

    engine_db = _EngineDB()
    web_db = _WebDB()
    monkeypatch.setattr(se, "db", engine_db, raising=False)
    monkeypatch.setattr(se.config, "SEARCH_MEMORY_INDEX_ENABLED", True, raising=False)
    # מנוע טרי — בלי אינדקס של טסט אחר בזיכרון של המופע המשותף.
    monkeypatch.setattr(wa, "search_engine", se.AdvancedSearchEngine(), raising=False)
    monkeypatch.setattr(wa, "get_db", lambda: web_db, raising=True)
    # בלי קאש של תשובות: כל קריאה מגיעה לחיפוש עצמו.
    monkeypatch.setattr(wa.cache, "is_enabled", False, raising=False)
    monkeypatch.setitem(wa.app.config, "SECRET_KEY", "search-global-honest-answers")
    client = wa.app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = USER_ID
        sess["user_data"] = {"id": USER_ID, "is_admin": False, "is_premium": False}

    def search(query, search_type="content"):
        return client.post("/api/search/global", json={"query": query, "search_type": search_type})

    search.wa = wa
    search.engine_db = engine_db
    search.web_db = web_db
    return search


def test_content_that_is_not_found_answers_no_results_and_runs_no_other_search(api):
    """``user get`` לא כתוב באף קובץ. עד התיקון חזר כאן ``fallback.py`` מ-``$text``."""
    response = api("user get")
    assert response.status_code == 200, response.get_data(as_text=True)
    body = response.get_json()
    assert body["results"] == [] and body["total_results"] == 0, body
    assert api.web_db.code_snippets.aggregated == [], "רץ חיפוש אחר במונגו"


def test_content_that_is_found_is_found(api):
    body = api("get user").get_json()
    assert [r["file_name"] for r in body["results"]] == ["b.py"]
    assert body["words_search_suggested"] is False


@pytest.mark.parametrize(
    ("query", "search_type", "suggested"),
    [
        ("user get", "content", True),      # שתי מילים, והמחרוזת לא נמצאה
        ("get_user", "content", False),     # מילה אחת בדיוק — "טקסט" לא ימצא יותר
        ("zzz qqq", "text", False),         # רק אחרי "תוכן"
        ("user get", "semantic", False),    # "חיפוש חכם" שנפל בדפדפן מגיע לכאן כ"תוכן" — ההצעה לא שלו
    ],
)
def test_a_words_search_is_offered_only_after_content_found_nothing(api, query, search_type, suggested):
    body = api(query, search_type).get_json()
    assert body["results"] == []
    assert body["words_search_suggested"] is suggested


def test_the_offered_words_search_finds_the_words(api):
    """מה שההצעה מריצה: "טקסט" על אותה שאילתה — כל מילה בנפרד."""
    body = api("user get", "text").get_json()
    assert {r["file_name"] for r in body["results"]} == {"a.py", "b.py"}


@pytest.mark.parametrize("search_type", ["content", "text", "regex", "fuzzy", "function"])
def test_a_failing_engine_is_an_error_not_no_results(api, search_type):
    api.engine_db.down = True
    response = api("get", search_type)
    assert response.status_code == 500, response.get_data(as_text=True)
    assert response.get_json()["error"] == "אירעה שגיאה בחיפוש"
    assert api.web_db.code_snippets.aggregated == []


@pytest.mark.parametrize("search_type", ["text", "function"])
def test_a_type_that_needs_the_disabled_index_says_it_is_unavailable(api, monkeypatch, search_type):
    monkeypatch.setattr(se.config, "SEARCH_MEMORY_INDEX_ENABLED", False, raising=False)
    response = api("get", search_type)
    assert response.status_code == 503, response.get_data(as_text=True)
    assert response.get_json()["error"] == "סוג החיפוש הזה לא זמין בשרת הזה."
    assert api.web_db.code_snippets.aggregated == []


def test_without_the_engine_the_search_says_it_is_unavailable(api, monkeypatch):
    monkeypatch.setattr(api.wa, "search_engine", None, raising=False)
    response = api("get")
    assert response.status_code == 503, response.get_data(as_text=True)
    assert response.get_json()["error"] == "החיפוש לא זמין כרגע בשרת."
    assert api.web_db.code_snippets.aggregated == []


# --------------------------------------------------------------------------- הקאש של התשובות


class _FakeCache:
    """קאש תשובות שזוכר אילו מפתחות נקראו, ומגיש ``served`` לכל מפתח — כמו תשובה שנשמרה קודם."""

    is_enabled = True

    def __init__(self, served=None):
        self.served = served
        self.read_keys = []

    def get(self, key):
        self.read_keys.append(key)
        return self.served

    def set_dynamic(self, *a, **k):
        return True


def test_the_cache_key_carries_the_answer_version(api, monkeypatch):
    """שינוי במה שחיפוש עונה מעלה את ``_SEARCH_RESPONSE_CACHE_VERSION``, וזה מחליף את המפתח: תשובה שנשמרה
    לפני הפריסה — למשל עם תוצאות הגיבוי — לא מוגשת אחריה."""
    fake = _FakeCache()
    monkeypatch.setattr(api.wa, "cache", fake, raising=True)
    api("get user")
    monkeypatch.setattr(api.wa, "_SEARCH_RESPONSE_CACHE_VERSION", api.wa._SEARCH_RESPONSE_CACHE_VERSION + 1, raising=True)
    api("get user")
    assert len(fake.read_keys) == 2 and fake.read_keys[0] != fake.read_keys[1], fake.read_keys


def test_a_cached_answer_is_not_served_for_a_type_that_is_now_unavailable(api, monkeypatch):
    """"טקסט" נשמר בקאש כשהאינדקס היה דלוק. אחרי שכובה — 503, ולא התשובה מהקאש."""
    cached = {"success": True, "query": "get", "total_results": 1, "results": [{"file_name": "a.py"}]}
    fake = _FakeCache(served=cached)
    monkeypatch.setattr(api.wa, "cache", fake, raising=True)
    monkeypatch.setattr(se.config, "SEARCH_MEMORY_INDEX_ENABLED", False, raising=False)
    response = api("get", "text")
    assert response.status_code == 503, response.get_data(as_text=True)
    assert fake.read_keys == [], "הקאש נקרא לפני שנבדק שהסוג זמין"
