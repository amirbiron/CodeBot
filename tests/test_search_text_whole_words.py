"""חיפוש "טקסט" מוצא כל מילה בשאילתה כמילה שלמה — לא בתוך מילה אחרת.

**הבאג.** עד דצמבר 2026 ``_text_search`` חיפש כל מילה גם **בתוך** כל מילה באינדקס: ``port`` מצא את
``report`` ואת ``import``, ו-``id`` מצא את ``width``. ההתאמה החלקית הייתה שם כי האינדקס שמר את
``user_id`` ואת ``getUserId`` כמילה אחת, ואת ``הקובץ`` כמילה אחת, וכך ``user`` ו-``קובץ`` נמצאו רק
בזכותה. התיקון לימד את האינדקס מה זו מילה (``_token_search_terms``): החלקים של שם בקוד, ובעברית גם
המילה בלי אותיות השימוש שבראשה. מעבר לזה — מילה שלמה בלבד.

הבדיקות עוברות דרך ``search`` והאינדקס האמיתי (``rebuild_index``), מול מסד מדומה. מספיק שמילה אחת
מהשאילתה תופיע, וקובץ עם יותר מילים עולה למעלה — זו ההחלטה, והיא נבדקת כאן.
"""

from __future__ import annotations

import pytest

import search_engine as se

FILES = {
    "imports.py": "import os\nfrom x import y\n",
    "report.py": "def make_report():\n    pass\n",
    "port.py": "PORT = 8080\nport = PORT\n",
    "layout.css": ".box { width: 10px; }\n",
    "ids.py": "user_id = 1\n",
    "camel.js": "const getUserId = () => 1;\nclass XMLParser {}\n",
    "saving.md": "שמירה\nשמירת הקובץ בתיקייה\n",
    "new.md": "קובץ חדש\n",
    "both.py": "port = 1\nwidth = 2\n",
}


def _doc(name: str) -> dict:
    now = se.datetime.now(se.timezone.utc)
    return {"file_name": name, "code": FILES[name], "programming_language": "text", "tags": [],
            "created_at": now, "updated_at": now, "version": 1}


class _DB:
    def get_user_files(self, user_id, limit=50, *, skip=0, projection=None, raise_on_error=False):
        return [_doc(n) for n in FILES][skip:skip + limit]

    def get_latest_versions_by_names(self, user_id, names, projection=None):
        return {n: _doc(n) for n in names if n in FILES}


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setattr(se, "db", _DB(), raising=False)
    monkeypatch.setattr(se.config, "SEARCH_MEMORY_INDEX_ENABLED", True, raising=False)
    return se.AdvancedSearchEngine()


def _found(engine, query: str) -> dict:
    results = engine.search(user_id=1, query=query, search_type=se.SearchType.TEXT, raise_on_error=True)
    return {r.file_name: r.relevance_score for r in results}


def test_a_word_is_not_found_inside_another_word(engine):
    """``port`` לא בתוך ``report`` ו-``import``; ``id`` לא בתוך ``width``."""
    assert set(_found(engine, "port")) == {"port.py", "both.py"}
    assert set(_found(engine, "id")) == {"ids.py", "camel.js"}


def test_a_word_is_found_as_a_part_of_a_name_in_code(engine):
    """``user_id``, ``getUserId`` ו-``XMLParser`` — שלוש צורות של שם, וכל חלק נמצא כמילה שלמה."""
    assert set(_found(engine, "user")) == {"ids.py", "camel.js"}
    assert set(_found(engine, "parser")) == {"camel.js"}
    assert set(_found(engine, "xml")) == {"camel.js"}


def test_a_hebrew_word_is_found_with_prefix_letters(engine):
    """``קובץ`` נמצא גם ב-``הקובץ``. מילה שלמה נספרת יותר מאותה מילה עם אותיות שימוש."""
    assert _found(engine, "קובץ") == {"new.md": 2.0, "saving.md": 1.0}


def test_one_word_is_enough_and_more_words_rank_higher(engine):
    """``port width``: הקובץ עם שתי המילים ראשון, ואחריו הקבצים עם אחת מהן."""
    results = engine.search(user_id=1, query="port width", search_type=se.SearchType.TEXT, raise_on_error=True)
    names = [r.file_name for r in results]
    assert names[0] == "both.py", names
    assert set(names) == {"both.py", "port.py", "layout.css"}, names


def test_the_excerpt_is_built_around_a_whole_word_line(engine, monkeypatch):
    """הקטע מוצג סביב שורה עם המילה השלמה, ולא סביב ``report`` שקודם לה בקובץ — והמילה מסומנת כמילה שלמה.

    המנוע אומר איפה (``locate_match``), והקטע נבנה ב-``services/search_excerpt.py``, כמו ב-``api_search_global``.
    """
    from services.search_excerpt import build_excerpt

    monkeypatch.setitem(FILES, "mixed.py", "def report():\n    pass\n" + "x = 0\n" * 30 + "port = 1\n")
    results = engine.search(user_id=1, query="port", search_type=se.SearchType.TEXT, raise_on_error=True)
    result = next(r for r in results if r.file_name == "mixed.py")
    spot, mark = se.locate_match(result.content, result.match)
    excerpt = build_excerpt(result.content, markdown=False, spot=spot, mark=mark)
    assert "port = 1" in excerpt.text
    assert "report" not in excerpt.text, excerpt.text
    assert (mark.mode, mark.terms) == ("words", ("port",))


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("get_user_id", {"get_user_id", "get", "user", "id"}),
        ("getUserId", {"getuserid", "get", "user", "id"}),
        ("XMLParser", {"xmlparser", "xml", "parser"}),
        ("v2token", {"v2token", "v2", "token"}),
        ("__init__", {"__init__", "init"}),
        ("ושבקובץ", {"ושבקובץ", "שבקובץ", "בקובץ", "קובץ"}),
        ("שם", {"שם"}),
        ("בHTML", {"בhtml", "html"}),
    ],
)
def test_the_search_terms_of_a_word(token, expected):
    """המונחים שמילה נמצאת לפיהם. ``שם`` נשאר כמו שהוא: בלי ה-ש נשארת אות אחת."""
    assert se._token_search_terms(token) == expected


def test_a_search_does_not_split_the_query_into_parts(engine):
    """``getUserId`` בשאילתה מחפש את השם השלם, ולא ``get`` — שהיה מוצא כל קובץ עם ``get``."""
    assert engine.text_query_words("getUserId please") == ["getuserid", "please"]
    assert set(_found(engine, "getUserId")) == {"camel.js"}


@pytest.mark.parametrize(
    ("query", "differs"),
    [
        ("get user", True),      # שתי מילים — "טקסט" מחפש כל אחת לבד
        ("the user", True),      # מילת עצירה יורדת — "טקסט" מחפש רק ``user``
        ("user.", True),         # הנקודה יורדת
        ("get_user", False),     # מילה אחת בדיוק — "טקסט" מוצא רק מה ש"תוכן" כבר לא מצא
        ("Get_User", False),
        ("x", False),            # מילה של תו אחד — "טקסט" לא מחפש כלום
    ],
)
def test_when_a_words_search_is_worth_offering(engine, query, differs):
    assert engine.words_search_differs(query) is differs


def test_no_words_search_is_offered_when_the_index_is_off(engine, monkeypatch):
    monkeypatch.setattr(se.config, "SEARCH_MEMORY_INDEX_ENABLED", False, raising=False)
    assert engine.words_search_differs("get user") is False
