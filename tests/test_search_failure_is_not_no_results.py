"""כשל של המסד בחיפוש הוא שגיאה, ולא "לא נמצאו תוצאות".

**הבאג.** כל ארבעת המסלולים שסורקים את הקבצים — "תוכן", Regex, "מטושטש" ובניית האינדקס של "טקסט" —
קראו דרך ``get_user_files``, שמחזיר ``[]`` כשהמסד נכשל. סריקה שנכשלה נראתה כמו משתמש בלי קבצים, וב-WebApp
רשימה ריקה עברה לחיפוש אחר במונגו. ובאינדקס: בנייה שנכשלה סימנה את עצמה כטרייה ל-30 דקות, ריקה.

**התיקון.** קריאה אחת לכולם (``_iter_user_file_pages``) עם ``raise_on_error=True``; ``search`` מעביר את
החריגה כשמבקשים ממנו (``raise_on_error``); ו-``rebuild_index`` בונה במבנים מקומיים ומפרסם רק בסוף.
"""

from __future__ import annotations

import pytest

import cache_manager as cm_mod
import search_engine as se


class _DbDown(Exception):
    """כשל של המסד."""


def _doc(name, code):
    now = se.datetime.now(se.timezone.utc)
    return {"file_name": name, "code": code, "programming_language": "text", "tags": [],
            "created_at": now, "updated_at": now, "version": 1}


class _DB:
    """מסד שהחיפוש קורא ממנו. ``down`` מפיל את הקריאה של הקבצים — כמו ``_fetch_user_files`` עם ``raise_on_error``."""

    def __init__(self):
        self.down = False
        self.asked_to_raise = []

    def get_user_files(self, user_id, limit=50, *, skip=0, projection=None, raise_on_error=False):
        self.asked_to_raise.append(raise_on_error)
        if self.down:
            raise _DbDown("connection reset")
        return [] if skip else [_doc("a.py", "needle = 1\n")]

    def get_latest_versions_by_names(self, user_id, names, projection=None):
        return {n: _doc(n, "needle = 1\n") for n in names}


@pytest.fixture
def db(monkeypatch):
    stub = _DB()
    monkeypatch.setattr(se, "db", stub, raising=False)
    monkeypatch.setattr(se.config, "SEARCH_MEMORY_INDEX_ENABLED", True, raising=False)
    return stub


SCANNING_TYPES = [se.SearchType.CONTENT, se.SearchType.REGEX, se.SearchType.FUZZY, se.SearchType.TEXT,
                  se.SearchType.FUNCTION]


@pytest.mark.parametrize("search_type", SCANNING_TYPES)
def test_every_search_type_reads_files_asking_to_raise(db, search_type):
    """הקריאה מבקשת לזרוק בכשל — בכל סוג. בלי זה ``_fetch_user_files`` מחזיר ``[]``, וגם נכנס לקאש."""
    se.AdvancedSearchEngine().search(1, "needle", search_type=search_type, raise_on_error=True)
    assert db.asked_to_raise and all(db.asked_to_raise), db.asked_to_raise


@pytest.mark.parametrize("search_type", SCANNING_TYPES)
def test_a_failing_database_raises_when_asked(db, search_type):
    db.down = True
    with pytest.raises(_DbDown):
        se.AdvancedSearchEngine().search(1, "needle", search_type=search_type, raise_on_error=True)


def test_without_raise_on_error_a_failure_is_still_an_empty_list_and_an_event(db, monkeypatch):
    """ברירת המחדל לא זזה: ``_fallback_text_search`` של החיפוש החכם קורא בלי הדגל."""
    events = []
    monkeypatch.setattr(se, "emit_event", lambda name, **kw: events.append(name), raising=False)
    db.down = True
    assert se.AdvancedSearchEngine().search(1, "needle", search_type=se.SearchType.CONTENT) == []
    assert "search_error" in events


def test_a_failed_rebuild_keeps_the_previous_index_and_its_age(db):
    """בנייה שנכשלה לא מרוקנת את האינדקס, ולא מסמנת אותו כטרי — הבנייה הבאה תנסה שוב."""
    index = se.SearchIndex()
    index.rebuild_index(1)
    built_at = index.last_update
    assert index.term_index.get("needle") == {"1:a.py"}

    db.down = True
    with pytest.raises(_DbDown):
        index.rebuild_index(1)

    assert index.term_index.get("needle") == {"1:a.py"}, "האינדקס התרוקן בבנייה שנכשלה"
    assert index.word_index.get("needle") == {"1:a.py"}
    assert index.last_update == built_at, "בנייה שנכשלה סימנה את האינדקס כטרי"


def test_a_failed_warm_up_does_not_fail_a_search_that_does_not_read_the_index(db, monkeypatch, caplog):
    """החימום (``SEARCH_MEMORY_INDEX_EAGER_BUILD``) הוא בשביל ההשלמה. בנייה שנכשלה בו נרשמת, והחיפוש ממשיך."""
    monkeypatch.setattr(se.config, "SEARCH_MEMORY_INDEX_EAGER_BUILD", True, raising=False)
    engine = se.AdvancedSearchEngine()
    monkeypatch.setattr(engine, "_get_index_for_search",
                        lambda user_id: (_ for _ in ()).throw(_DbDown("index build failed")))

    results = engine.search(1, "needle", search_type=se.SearchType.CONTENT, raise_on_error=True)

    assert [r.file_name for r in results] == ["a.py"]
    assert any(getattr(r, "event", None) == "search_index_warmup_failed" for r in caplog.records)


# --------------------------------------------------------------------------- הקאש של רשימת הקבצים


@pytest.fixture
def _clean_local_cache():
    cm_mod._local_cache_store.clear()
    yield
    cm_mod._local_cache_store.clear()


class _Counter:
    """מונה מחוץ ל-``__dict__`` של האוסף, כדי שלא ישנה את מפתח הקאש (``tests/test_search_code_failure_is_not_cached.py``)."""

    def __init__(self):
        self.n = 0


class _FlakyCollection:
    """אוסף שנופל ב-``aggregate`` בקריאה הראשונה, ואחריה מחזיר קובץ אחד."""

    def __init__(self):
        self.id = "coll-user-files"
        self._counter = _Counter()

    @property
    def calls(self):
        return self._counter.n

    def aggregate(self, pipeline, **kwargs):
        self._counter.n += 1
        if self._counter.n == 1:
            raise _DbDown("connection reset")
        return iter([{"_id": "id-a", "file_name": "a.py", "updated_at": 1}])


class _Manager:
    def __init__(self, collection):
        self.id = "mgr-user-files"
        self.collection = collection


def test_the_cached_file_list_raises_on_failure_and_does_not_cache_it(_clean_local_cache, monkeypatch):
    """``Repository.get_user_files(raise_on_error=True)``: כשל עולה דרך ``@cached``, ולא נשמר בו.

    בלי הדגל, הכשל היה חוזר כ-``[]`` — ו-``cached`` שומר כל ערך חוץ מ-``None``, כלומר "אין קבצים" ל-120 שניות.
    """
    from database.repository import Repository

    monkeypatch.setattr(cm_mod.cache, "get", lambda _k: None, raising=True)
    monkeypatch.setattr(cm_mod.cache, "set", lambda *a, **k: False, raising=True)
    repo = Repository.__new__(Repository)
    coll = _FlakyCollection()
    repo.manager = _Manager(coll)
    projection = {"file_name": 1}

    with pytest.raises(_DbDown):
        repo.get_user_files(7, 50, skip=0, projection=projection, raise_on_error=True)
    assert cm_mod._local_cache_store == {}, "הכשל נכתב לקאש"

    rows = repo.get_user_files(7, 50, skip=0, projection=projection, raise_on_error=True)
    assert coll.calls == 2
    assert [r["file_name"] for r in rows] == ["a.py"]
