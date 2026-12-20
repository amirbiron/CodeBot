"""הקטע בכרטיס של תוצאה ב-``POST /api/search/global`` וב-``POST /api/search/semantic`` — דרך ה-API, כמו הדפדפן.

**הבאג.** עד דצמבר 2026 "טקסט", Regex, "מטושטש" ו"פונקציות" בנו חלון של עשר שורות מעל השורה המתאימה ועשר מתחתיה
(``_create_context_preview``), ו-``api_search_global`` שמר ממנו רק את 200 התווים הראשונים. כשעשר השורות שמעל ארוכות
יחד מ-200 תווים, המילה שחיפשו לא הופיעה בכרטיס בכלל. "תוכן" חתך 50 תווים לכל צד, באמצע מילה.

**מה נבדק כאן.** לכל סוג חיפוש מילולי — המילה נמצאת בקטע שחוזר (``excerpt.text``), גם כשמעליה מאות תווים; קובץ
Markdown מקבל קטע מרונדר מיחידות שלמות עם הכותרת של הסעיף; "חיפוש חכם" מקבל קטע רק לתוצאות של העמוד, מהתוכן שנקרא
בשאילתה אחת עם ``user_id``. המנוע והמסד מדומים כמו ב-``tests/test_search_global_api_honest_answers.py``.
"""

from __future__ import annotations

import pytest
from bson import ObjectId

import search_engine as se

USER_ID = 4343

#: מאות תווים מעל ההתאמה: עשר שורות ארוכות. עד התיקון החלון התחיל בהן, ו-200 התווים נגמרו לפני ההתאמה.
FILLER = "".join(f"filler_{i} = '{'x' * 60}'\n" for i in range(12))

FILES = {
    "far.py": FILLER + "def needle_func():\n    return marker_word\n" + FILLER,
    "doc.md": (
        "# מדריך\n\nפתיחה.\n\n## התקנה\n\n"
        # פסקה אחת ארוכה מהתקציב: היא לא נכנסת לקטע, ולכן הכותרת שמעליה נשלחת לחוד.
        + "".join(f"שורה {i} בהסבר, עם עוד קצת טקסט כדי שתהיה ארוכה.\n" for i in range(60))
        + "\nפסקה עם marker_word באמצע, ו-[קישור][ref].\n\n## שימוש\n\n"
        # ועוד פסקה ארוכה לפני ההגדרה של הקישור, כדי שההגדרה תהיה מחוץ לקטע.
        + "".join(f"הסבר {i} על השימוש, ארוך מספיק כדי למלא את התקציב.\n" for i in range(60))
        + "\n[ref]: https://example.com/doc\n"
    ),
}


def _doc(name):
    now = se.datetime.now(se.timezone.utc)
    language = "markdown" if name.endswith(".md") else "python"
    return {"_id": ObjectId(), "file_name": name, "code": FILES[name],
            "programming_language": language, "tags": [], "created_at": now, "updated_at": now, "version": 1}


class _EngineDB:
    def get_user_files(self, user_id, limit=50, *, skip=0, projection=None, raise_on_error=False):
        return [] if skip else [_doc(n) for n in FILES]

    def get_latest_versions_by_names(self, user_id, names, projection=None):
        return {n: _doc(n) for n in names if n in FILES}


class _Snippets:
    def __init__(self):
        self.finds = []

    def find_one(self, *args, **kwargs):
        return None

    def find(self, query, projection=None):
        self.finds.append(query)
        return iter([])


class _WebDB:
    def __init__(self):
        self.code_snippets = _Snippets()


@pytest.fixture
def api(monkeypatch):
    import webapp.app as wa

    monkeypatch.setattr(se, "db", _EngineDB(), raising=False)
    monkeypatch.setattr(se.config, "SEARCH_MEMORY_INDEX_ENABLED", True, raising=False)
    monkeypatch.setattr(wa, "search_engine", se.AdvancedSearchEngine(), raising=False)
    web_db = _WebDB()
    monkeypatch.setattr(wa, "get_db", lambda: web_db, raising=True)
    monkeypatch.setattr(wa.cache, "is_enabled", False, raising=False)
    monkeypatch.setitem(wa.app.config, "SECRET_KEY", "search-excerpt-api")
    client = wa.app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = USER_ID
        sess["user_data"] = {"id": USER_ID, "is_admin": False, "is_premium": False}

    def search(query, search_type="content", **extra):
        response = client.post("/api/search/global", json={"query": query, "search_type": search_type, **extra})
        assert response.status_code == 200, response.get_data(as_text=True)
        return {r["file_name"]: r for r in response.get_json()["results"]}

    search.client = client
    search.web_db = web_db
    search.wa = wa
    return search


@pytest.mark.parametrize(
    ("search_type", "query"),
    [
        ("content", "marker_word"),
        ("text", "marker_word"),
        ("regex", r"marker_\w+"),
        ("fuzzy", "marker_word"),
    ],
)
def test_the_word_is_in_the_excerpt_even_with_hundreds_of_characters_above_it(api, search_type, query):
    """המילה בקטע של קובץ הקוד, ובשורות שלמות. עד התיקון: "טקסט", Regex ו"מטושטש" החזירו את 200 התווים הראשונים
    של החלון — שורות ה-``filler`` — ו"תוכן" חתך באמצע שורה."""
    result = api(query, search_type)["far.py"]
    excerpt = result["excerpt"]
    assert excerpt["kind"] == "code"
    assert "marker_word" in excerpt["text"], excerpt["text"]
    lines = FILES["far.py"].split("\n")
    assert all(line in lines for line in excerpt["text"].split("\n")), "שורה חתוכה בקטע של קוד"
    assert "snippet" not in result and "highlights" not in result


def test_a_function_search_shows_the_line_of_the_name(api):
    result = api("needle", "function")["far.py"]
    assert "def needle_func():" in result["excerpt"]["text"]
    assert result["excerpt"]["mark"] == {"mode": "literal", "terms": ["needle"]}


@pytest.mark.parametrize(
    ("search_type", "mark"),
    [
        ("content", {"mode": "literal", "terms": ["marker_word"]}),
        ("text", {"mode": "words", "terms": ["marker_word"]}),
    ],
)
def test_the_server_sends_what_to_mark_and_not_offsets(api, search_type, mark):
    """הסימון בדפדפן, אחרי הרינדור: השרת שולח מה לסמן. היסטים של פייתון זזים ב-JS כשיש אימוג'י לפני ההתאמה."""
    assert api("marker_word", search_type)["far.py"]["excerpt"]["mark"] == mark


def test_a_markdown_file_gets_a_rendered_excerpt_of_whole_units_with_its_section_heading(api):
    excerpt = api("marker_word")["doc.md"]["excerpt"]
    assert excerpt["kind"] == "markdown" and excerpt["render"] is True
    assert "פסקה עם marker_word באמצע, ו-[קישור][ref]." in excerpt["text"].split("\n")
    assert excerpt["heading"] == "התקנה"
    # ההגדרה של הקישור מחוץ לקטע, ולכן היא נשלחת בנפרד — לרינדור בלבד.
    assert excerpt["definitions"] == "[ref]: <https://example.com/doc>"
    assert "[ref]:" not in excerpt["text"]
    assert len(excerpt["text"]) <= 1_600, len(excerpt["text"])


def test_the_cache_version_is_part_of_the_key_and_was_raised(api):
    """מבנה התשובה השתנה (``excerpt`` במקום ``snippet``). תשובה ישנה מהקאש הייתה מגיעה לקוד החדש בלי קטע."""
    assert api.wa._SEARCH_RESPONSE_CACHE_VERSION == 3


# --------------------------------------------------------------------------- "חיפוש חכם"


def test_the_semantic_search_builds_excerpts_only_for_the_page_from_one_query(api, monkeypatch):
    """הדפדפן מבקש את כל התוצאות מההתחלה ועד סוף העמוד. השרת קורא את התוכן רק של העמוד, בשאילתה אחת עם ``user_id``,
    ובונה קטע מהיחידות שהנתח מכסה — בלי סימון של מילה."""
    oids = [ObjectId() for _ in range(3)]
    content = "# כותרת\n\nפסקה ראשונה.\n\n## חלק\n\nהפסקה שהנתח מצא.\n\nסוף.\n"

    async def fake_semantic(user_id, query, limit, language_filter):
        return [
            se.SearchResult(file_name=f"f{i}.md", content="", programming_language="markdown", tags=[],
                            created_at=se.datetime.now(se.timezone.utc), updated_at=se.datetime.now(se.timezone.utc),
                            version=1, relevance_score=0.03, snippet_id=str(oids[i]),
                            matches=[{"startLine": 7, "endLine": 7, "chunkIndex": 0}],
                            match=se._chunk_rule(7, 7))
            for i in range(3)
        ]

    monkeypatch.setattr(api.wa, "semantic_search", fake_semantic, raising=True)
    docs = {str(oid): {"_id": oid, "code": content, "programming_language": "markdown"} for oid in oids}

    def find(query, projection=None):
        api.web_db.code_snippets.finds.append(query)
        return iter([docs[str(oid)] for oid in query["_id"]["$in"]])

    monkeypatch.setattr(api.web_db.code_snippets, "find", find)
    response = api.client.post("/api/search/semantic",
                               json={"query": "משהו", "limit": 3, "page": 2, "per_page": 2})
    assert response.status_code == 200, response.get_data(as_text=True)
    results = response.get_json()["results"]
    assert [r["excerpt"] is not None for r in results] == [False, False, True]
    assert api.web_db.code_snippets.finds == [{"_id": {"$in": [oids[2]]}, "user_id": USER_ID}]
    excerpt = results[2]["excerpt"]
    assert "הפסקה שהנתח מצא." in excerpt["text"]
    assert excerpt["mark"] == {"mode": "none", "terms": []}
    assert "preview" not in results[2]
