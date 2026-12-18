"""חיפוש טקסט אינו רשאי לשנות את האינדקס שהוא קורא ממנו.

``_text_search`` שלף פעם את קבוצת הקבצים של מילה עם ``word_index.get(word, set())``
— שמחזיר את **הקבוצה השמורה עצמה** כשהמילה קיימת — ואז הרחיב אותה ב-``update``
עם התאמות חלקיות. מאותו רגע ולכל חיי האינדקס, התאמות חלקיות נספרו כהתאמות
מדויקות וקיבלו ניקוד 2.0 במקום 1.0, כלומר הדירוג נשחק בכל חיפוש נוסף.

מאז דצמבר 2026 החיפוש לא מרחיב קבוצה בכלל: הוא קורא את ``term_index`` (מונחי
החיפוש) ואת ``word_index`` (המילים כמו שהן). הבדיקות כאן שומרות על אותו חוזה:
החיפוש קורא, ולא כותב — גם לא מילה חדשה ב-``defaultdict``.
"""

import search_engine as se


def _doc(name, code):
    now = se.datetime.now(se.timezone.utc)
    return {"file_name": name, "code": code, "programming_language": "python",
            "tags": [], "created_at": now, "updated_at": now, "version": 1}


DOCS = {
    # ``need`` כמילה שלמה, ו-``need`` כחלק של שם (``need_le``): התאמה מדויקת מול חלק של שם.
    "a.py": _doc("a.py", "need"),
    "b.py": _doc("b.py", "need_le"),
}


class _DB:
    def get_user_files(self, user_id, limit=50, *, skip=0, projection=None, raise_on_error=False):
        return [] if skip else [dict(d) for d in DOCS.values()]

    def get_latest_versions_by_names(self, user_id, names, projection=None):
        return {n: dict(DOCS[n]) for n in names if n in DOCS}


def _built_index(monkeypatch):
    monkeypatch.setattr(se, "db", _DB(), raising=False)
    index = se.SearchIndex()
    index.rebuild_index(1)
    return index


def _snapshot(index):
    return (
        {k: set(v) for k, v in index.word_index.items()},
        {k: set(v) for k, v in index.term_index.items()},
    )


def test_text_search_does_not_pollute_the_stored_sets(monkeypatch):
    index = _built_index(monkeypatch)
    before = _snapshot(index)

    engine = se.AdvancedSearchEngine()
    engine._text_search("need", index, user_id=1)
    # מילה שאינה באינדקס: ``[]`` על ``defaultdict`` היה מוסיף אותה כמפתח ריק.
    engine._text_search("absent", index, user_id=1)

    assert _snapshot(index) == before, "החיפוש שינה את האינדקס שהוא קרא ממנו"


def test_repeated_searches_keep_scoring_exact_matches_higher(monkeypatch):
    """הניקוד יציב בין חיפושים — מילה שלמה 2.0, חלק של שם 1.0, גם בפעם השנייה."""
    index = _built_index(monkeypatch)
    engine = se.AdvancedSearchEngine()

    first = {r.file_name: r.relevance_score for r in engine._text_search("need", index, 1)}
    second = {r.file_name: r.relevance_score for r in engine._text_search("need", index, 1)}

    assert first == second, "הניקוד השתנה בין שני חיפושים זהים על אותו אינדקס"
    assert first == {"a.py": 2.0, "b.py": 1.0}, first
