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


#: שורה ארוכה מ-``MAX_LINE_CHARS``, וההתאמה אחרי התו ה-2,000 שלה — כמו פסקה עברית בלי שבירת שורות בקובץ טקסט.
WIDE_LINE = "intro = '" + "wide " * 500 + "marker_word' + tail\n"


@pytest.mark.parametrize("search_type", ["text", "content", "regex"])
def test_a_match_past_the_line_cut_is_in_the_excerpt(api, monkeypatch, search_type):
    """שורה ארוכה נחתכת סביב ההתאמה. עד התיקון "טקסט" החזיר רק את השורה, בלי עמודה, והשורה נחתכה מתחילתה — כלומר
    בלי המילה. "תוכן" ו-Regex כבר החזירו עמודה, והם כאן כדי שהתיקון לא ישבור אותם."""
    import services.search_excerpt as sx

    monkeypatch.setitem(FILES, "wide.py", "x = 1\n" + WIDE_LINE + "y = 2\n")
    assert WIDE_LINE.index("marker_word") > sx.MAX_LINE_CHARS
    query = r"marker_\w+" if search_type == "regex" else "marker_word"
    excerpt = api(query, search_type)["wide.py"]["excerpt"]
    assert "marker_word" in excerpt["text"], excerpt["text"][:200]


def test_a_file_with_lone_carriage_returns_is_split_into_its_lines(api, monkeypatch):
    """``\\r`` בודד הוא מעבר שורה — בדפדפן וב-markdown-it. עד התיקון המנוע והקטע פיצלו לפי ``\\n`` בלבד: הקובץ היה
    שורה אחת, "טקסט" בחר את השורה הראשונה מעמודה 0, והקטע נחתך לפני ההתאמה."""
    import services.search_excerpt as sx

    lines = [f"line_{i} = '{'y' * 60}'" for i in range(60)]
    lines[45] = "found = marker_word"
    content = "\r".join(lines)
    monkeypatch.setitem(FILES, "old_mac.py", content)
    excerpt = api("marker_word", "text")["old_mac.py"]["excerpt"]
    shown = excerpt["text"].split("\n")
    assert "found = marker_word" in shown, excerpt["text"][:200]
    assert shown == lines[45 - sx.CODE_CONTEXT_LINES:46 + sx.CODE_CONTEXT_LINES]


def test_a_regex_match_across_lines_is_shown_whole(api, monkeypatch):
    """Regex שחוצה שורות מוצג מהשורה שבה הוא מתחיל עד זו שבה הוא נגמר. עד התיקון רק השורה הראשונה נחשבה, והקטע נגמר
    שלוש שורות אחריה — לפני סוף ההתאמה."""
    body = "".join(f"    step_{i}()\n" for i in range(10))
    monkeypatch.setitem(FILES, "block.py", "def start_block():\n" + body + "    end_block()\n\nafter = 1\n")
    excerpt = api(r"start_block[\s\S]*?end_block", "regex")["block.py"]["excerpt"]
    assert "def start_block():" in excerpt["text"] and "    end_block()" in excerpt["text"], excerpt["text"]


def test_a_regex_match_of_the_whole_file_is_capped(api, monkeypatch):
    """בלי תקרה, ``[\\s\\S]+`` היה שולח בכל כרטיס את הקובץ כולו. ההתאמה מוצגת עד ``EXCERPT_TARGET_CHARS``, ואחריה
    ``OMITTED``."""
    import services.search_excerpt as sx

    monkeypatch.setitem(FILES, "big.py", "".join(f"value_{i} = '{'z' * 70}'\n" for i in range(400)))
    excerpt = api(r"value_0[\s\S]+", "regex")["big.py"]["excerpt"]
    assert excerpt["text"].endswith("\n" + sx.OMITTED), excerpt["text"][-100:]
    assert len(excerpt["text"]) <= sx.EXCERPT_TARGET_CHARS + len(sx.OMITTED) + 1, len(excerpt["text"])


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


def _semantic_results(oids, match):
    return [
        se.SearchResult(file_name=f"f{i}.md", content="", programming_language="markdown", tags=[],
                        created_at=se.datetime.now(se.timezone.utc), updated_at=se.datetime.now(se.timezone.utc),
                        version=1, relevance_score=0.03, snippet_id=str(oid),
                        matches=[{"startLine": 1, "endLine": 1, "chunkIndex": 0}], match=match)
        for i, oid in enumerate(oids)
    ]


def test_the_semantic_limit_covers_the_requested_page(api, monkeypatch):
    """``page``/``per_page`` אומרים איזה חלק מהתוצאות מוצג, ו-``limit`` כמה תוצאות חוזרות. עד התיקון צרכן שביקש עמוד 2
    בלי להגדיל את ``limit`` קיבל עמוד ריק: השרת ביקש רק ``limit`` תוצאות, והעמוד היה אחריהן."""
    asked = []
    oids = [ObjectId() for _ in range(4)]

    async def fake_semantic(user_id, query, limit, language_filter):
        asked.append(limit)
        return _semantic_results(oids[:limit], se._chunk_rule(1, 1))

    monkeypatch.setattr(api.wa, "semantic_search", fake_semantic, raising=True)
    docs = {oid: {"_id": oid, "code": "# כותרת\n\nתוכן.\n", "programming_language": "markdown"} for oid in oids}
    monkeypatch.setattr(api.web_db.code_snippets, "find",
                        lambda query, projection=None: iter([docs[oid] for oid in query["_id"]["$in"]]))
    response = api.client.post("/api/search/semantic", json={"query": "משהו", "limit": 2, "page": 2, "per_page": 2})
    assert response.status_code == 200, response.get_data(as_text=True)
    assert asked == [4]
    results = response.get_json()["results"]
    assert [r["excerpt"] is not None for r in results] == [False, False, True, True]


def _post_semantic(api, monkeypatch, oids):
    async def fake_semantic(user_id, query, limit, language_filter):
        return _semantic_results(oids, se._chunk_rule(1, 1))

    monkeypatch.setattr(api.wa, "semantic_search", fake_semantic, raising=True)
    return api.client.post("/api/search/semantic", json={"query": "משהו", "limit": 2})


def test_the_semantic_results_come_back_without_excerpts_when_the_database_is_cooling_down(api, monkeypatch):
    """``get_db`` מחזיר ``None`` בחלון הצינון שלו. עד התיקון: ``AttributeError`` על ``None.code_snippets``, ו-500 על
    תוצאות שכבר היו בידינו."""
    monkeypatch.setattr(api.wa, "get_db", lambda: None, raising=True)
    response = _post_semantic(api, monkeypatch, [ObjectId(), ObjectId()])
    assert response.status_code == 200, response.get_data(as_text=True)
    assert [r["excerpt"] for r in response.get_json()["results"]] == [None, None]


def test_the_semantic_results_come_back_without_excerpts_when_the_database_fails(api, monkeypatch, caplog):
    from pymongo.errors import ServerSelectionTimeoutError

    def failing_find(query, projection=None):
        raise ServerSelectionTimeoutError("no primary")

    monkeypatch.setattr(api.web_db.code_snippets, "find", failing_find)
    with caplog.at_level("ERROR"):
        response = _post_semantic(api, monkeypatch, [ObjectId(), ObjectId()])
    assert response.status_code == 200, response.get_data(as_text=True)
    assert [r["excerpt"] for r in response.get_json()["results"]] == [None, None]
    assert any("reading the page contents failed" in r.getMessage() for r in caplog.records), caplog.text


def test_a_bug_while_reading_the_semantic_page_contents_is_not_labelled_a_database_failure(api, monkeypatch):
    """רק ``PyMongoError`` הוא "המסד לא ענה" (``RECURRING-PATTERNS.md`` R10). חריגה אחרת — באג — לא נבלעת לתוך
    התוצאות בלי קטע, ועולה למטפל של הראוט."""
    def broken_find(query, projection=None):
        raise TypeError("find() got an unexpected keyword argument")

    monkeypatch.setattr(api.web_db.code_snippets, "find", broken_find)
    response = _post_semantic(api, monkeypatch, [ObjectId(), ObjectId()])
    assert response.status_code == 500


def test_a_semantic_chunk_inside_a_long_line_is_in_the_excerpt(api, monkeypatch):
    """שורה ארוכה מהתקציב של הנתחים מתפצלת לכמה נתחים עם אותו מספר שורה (``_split_oversized_line``). עד התיקון
    הקטע ידע רק את השורה, והיא נחתכה מתחילתה — בלי הנתח שנמצא. הנתח עובר מהמסד (``codeChunk``) דרך
    ``_process_hybrid_results``, כמו בייצור."""
    import asyncio

    from services.chunking_service import split_code_to_chunks

    oid = ObjectId()
    content = "header = 1\n" + "data = '" + "".join(f"part{i:04d} " for i in range(600)) + "'\n"
    chunks = split_code_to_chunks(content)
    winner = next(c for c in chunks if "part0450" in c.content)
    assert winner.start_line == 2 and not winner.content.startswith("data =")
    raw = [{"snippetId": oid, "rrfScore": 0.5, "language": "python", "fileName": "long.py", "tags": [],
            "codeChunk": winner.content, "startLine": winner.start_line, "endLine": winner.end_line,
            "chunkIndex": winner.index}]
    results = asyncio.run(se._process_hybrid_results(raw, "משהו", 0.0, 10))

    async def fake_semantic(user_id, query, limit, language_filter):
        return results

    monkeypatch.setattr(api.wa, "semantic_search", fake_semantic, raising=True)
    monkeypatch.setattr(api.web_db.code_snippets, "find", lambda query, projection=None: iter(
        [{"_id": oid, "code": content, "programming_language": "python"}]))
    response = api.client.post("/api/search/semantic", json={"query": "משהו", "limit": 1})
    assert response.status_code == 200, response.get_data(as_text=True)
    excerpt = response.get_json()["results"][0]["excerpt"]
    assert "part0450" in excerpt["text"], excerpt["text"][:120]


def _semantic_excerpt(api, monkeypatch, content, chunk):
    """הקטע של נתח ``chunk`` (``CodeChunk`` של ה-chunker) מקובץ ``content``, דרך ``_process_hybrid_results`` וה-API."""
    import asyncio

    oid = ObjectId()
    raw = [{"snippetId": oid, "rrfScore": 0.5, "language": "python", "fileName": "long.py", "tags": [],
            "codeChunk": chunk.content, "startLine": chunk.start_line, "endLine": chunk.end_line,
            "chunkIndex": chunk.index}]
    results = asyncio.run(se._process_hybrid_results(raw, "משהו", 0.0, 10))

    async def fake_semantic(user_id, query, limit, language_filter):
        return results

    monkeypatch.setattr(api.wa, "semantic_search", fake_semantic, raising=True)
    monkeypatch.setattr(api.web_db.code_snippets, "find", lambda query, projection=None: iter(
        [{"_id": oid, "code": content, "programming_language": "python"}]))
    response = api.client.post("/api/search/semantic", json={"query": "משהו", "limit": 1})
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()["results"][0]["excerpt"]["text"]


#: 2,000 תווים לטיניים — חתיכה שלמה של שורה ארוכה (``CHUNK_MAX_BYTES``), בתוכן שאינו חוזר על עצמו.
PIECE = "".join(f"<{i:05d}>" for i in range(300))[:2000]


def test_a_chunk_whose_text_appears_earlier_in_the_line_is_found_where_it_was_cut(api, monkeypatch):
    """הטקסט של הנתח מופיע פעמיים באותה שורה: בעמודה 500, ובעמודה 4000 — שם ה-chunker חתך אותו. עד התיקון העמודה
    הייתה ההופעה הראשונה, והשורה נחתכה סביב 500; ``TRUE_CONTEXT`` שלפני 4000 לא הופיע. נתח מתחיל תמיד בתחילת
    יחידה של ה-chunker (``piece_columns``)."""
    from services.chunking_service import split_code_to_chunks

    line = "a" * 500 + PIECE + "b" * 1000 + "TRUE_CONTEXT" + "c" * 488 + PIECE + "d" * 1000
    assert line.index(PIECE, 501) == 4000
    content = "header = 1\n" + line + "\n"
    chunk = next(c for c in split_code_to_chunks(content) if c.content == PIECE)
    assert "TRUE_CONTEXT" in _semantic_excerpt(api, monkeypatch, content, chunk)


def test_a_chunk_that_continues_to_the_next_line_starts_where_its_first_line_ends_the_line(api, monkeypatch):
    """הנתח הוא סוף השורה הארוכה ועוד שורות. השורה הראשונה שלו מופיעה גם בתחילת חתיכה מוקדמת יותר (עמודה 2000) —
    אבל נתח שממשיך לשורה הבאה מגיע עד סוף השורה, ולכן הוא מתחיל ב-4000. עד התיקון — 2000, ו-``NEAR_END`` לא הופיע."""
    from services.chunking_service import split_code_to_chunks

    tail = "".join(f"[{i:03d}]" for i in range(120))[:600]
    line = "e" * 2000 + tail + "f" * 1100 + "NEAR_END" + "g" * 292 + tail
    assert len(line) == 4600 and line.rindex(tail) == 4000
    content = "header = 1\n" + line + "\nnext_line = 2\n"
    chunk = next(c for c in split_code_to_chunks(content) if c.content.startswith(tail + "\n"))
    assert "NEAR_END" in _semantic_excerpt(api, monkeypatch, content, chunk)


def test_regex_marks_are_what_it_finds_in_the_excerpt_and_not_the_whole_file(api, monkeypatch):
    """``[\\s\\S]+`` מוצא את הקובץ כולו. עד התיקון הטקסט של ההתאמה הוא שנשלח לסימון — כלומר הקובץ כולו, בכל כרטיס,
    בזמן שהקטע עצמו מוגבל. עכשיו מסומן מה שה-Regex מוצא בקטע עצמו (``Mark.shown_in``)."""
    content = "".join(f"value_{i} = '{'z' * 70}'\n" for i in range(400))
    monkeypatch.setitem(FILES, "big.py", content)
    excerpt = api(r"value_0[\s\S]+", "regex")["big.py"]["excerpt"]
    terms = excerpt["mark"]["terms"]
    assert terms and all(term in excerpt["text"] for term in terms), [len(t) for t in terms]
    assert sum(len(term) for term in terms) <= len(excerpt["text"])


@pytest.mark.parametrize(
    ("search_type", "query"),
    [("content", "alpha_line\r\nbeta_line"), ("regex", r"alpha_line\r?\nbeta_line")],
)
def test_a_mark_across_a_crlf_line_break_is_written_like_the_excerpt(api, monkeypatch, search_type, query):
    """הקטע מפצל לפי ``\\r\\n``, ``\\r`` או ``\\n`` ומחבר ב-``\\n``. עד התיקון מונח שחוצה ``\\r\\n`` נשלח כמו שהוא,
    ולא נמצא בקטע — כלומר לא סומן."""
    monkeypatch.setitem(FILES, "crlf.py", "first = 1\r\nalpha_line\r\nbeta_line\r\nlast = 2\r\n")
    excerpt = api(query, search_type)["crlf.py"]["excerpt"]
    assert excerpt["mark"]["terms"] == ["alpha_line\nbeta_line"], excerpt["mark"]
    assert "alpha_line\nbeta_line" in excerpt["text"]


def test_the_semantic_results_come_back_without_excerpts_when_connecting_fails(api, monkeypatch):
    """חיבור ראשון שנכשל: ``get_db`` זורק את החריגה של pymongo (``server_info``), ורק אחריו, בחלון הצינון, מחזיר
    ``None``. עד התיקון הקריאה הייתה מחוץ ל-``try``, והתשובה — 500."""
    from pymongo.errors import ServerSelectionTimeoutError

    def failing_get_db():
        raise ServerSelectionTimeoutError("no servers found yet")

    monkeypatch.setattr(api.wa, "get_db", failing_get_db, raising=True)
    response = _post_semantic(api, monkeypatch, [ObjectId(), ObjectId()])
    assert response.status_code == 200, response.get_data(as_text=True)
    assert [r["excerpt"] for r in response.get_json()["results"]] == [None, None]
