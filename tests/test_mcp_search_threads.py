"""``codekeeper_search_notes`` ותגובות בשרשורים — ה-backend וה-handler, מול אוספים מזויפים.

**מה נבדק כאן:** מתי מחפשים בתגובות (רק עם ``search_content``), איך הפגיעות בתגובות עוברות את השער
של פתק ריפו **לפני** שאילתת הפתקים שעליה חלה התקרה, מה פגיעה נושאת, ומה קורה כשהמסד נכשל. הצינור
של החיפוש בתגובות עצמו, וההצלבה עם אוסף הפתקים (ארכיון, שרשור יתום, תקרה), נבדקים מול מונגו אמיתי
ב-``tests/test_notes_search_threads_mongo.py``; כאן אוסף השרשורים מחזיר שורות בצורה של ה-``$group``.
"""

from __future__ import annotations

import pytest

pytest.importorskip("pymongo")

from bson import ObjectId  # noqa: E402
from pymongo.errors import OperationFailure  # noqa: E402

from mcp_server import handlers  # noqa: E402

USER = 7
NOTE = ObjectId("6a8cfe7e35f97a799c443601")
REPO_NOTE = ObjectId("6a8cfe7e35f97a799c443602")
ORPHAN = ObjectId("6a8cfe7e35f97a799c443603")
THREAD = ObjectId("6a8cfe7e35f97a799c443650")


class _Cursor:
    def __init__(self, rows):
        self._rows = list(rows)

    def sort(self, *args, **kwargs):
        return self

    def limit(self, n):
        self._rows = self._rows[:n]
        return self

    def __iter__(self):
        return iter(self._rows)


class _Notes:
    """``sticky_notes``: הקריאה לפי ``_id`` (השער) עונה מתוך ``docs``; שאילתת החיפוש מוקלטת ועונה
    ``search_rows`` — מה שהמסד היה מחזיר עליה."""

    def __init__(self, docs, search_rows):
        self.docs = {doc["_id"]: doc for doc in docs}
        self.search_rows = search_rows
        self.searches = []
        self.lookups = []

    def find(self, flt, projection=None):
        if "_id" in flt:  # השער: שדות היעד של הפתקים שנמצאו בתגובות
            self.lookups.append((flt, projection))
            wanted = flt["_id"]["$in"]
            return _Cursor([{k: v for k, v in self.docs[oid].items() if k == "_id" or k in projection}
                            for oid in wanted if oid in self.docs and self.docs[oid]["user_id"] == flt["user_id"]])
        self.searches.append(flt)
        return _Cursor(self.search_rows)


class _Threads:
    def __init__(self, rows=(), error=None):
        self.rows, self.error, self.pipelines = list(rows), error, []

    def aggregate(self, pipeline):
        self.pipelines.append(pipeline)
        if self.error is not None:
            raise self.error
        return iter(self.rows)


def _row(note_oid, snippet="קטע עם מיגרציה"):
    # ``top`` — ה-``output`` של ``$top`` בצינור: מזהה השרשור, הסטטוס, הקטע ושני דגלי החיתוך.
    return {"_id": str(note_oid), "top": [str(THREAD), "resolved", snippet, False, True]}


DOCS = [
    {"_id": NOTE, "user_id": USER, "board_id": "b1", "title": "פתק לוח"},
    {"_id": REPO_NOTE, "user_id": USER, "repo_name": "CodeBot", "repo_path": "app.py", "title": "פתק ריפו"},
]


def _backend(notes, threads):
    from mcp_server.backend import ProductionBackend

    b = ProductionBackend.__new__(ProductionBackend)
    b._notes_idx_done = True
    b._raw_mongo = lambda: {"sticky_notes": notes, "note_threads": threads}
    return b


def _comment_ids(flt):
    """המזהים שנכנסו לענף של הפתקים שנמצאו בתגובות — או ``[]`` כשאין ענף כזה."""
    for branch in flt.get("$or", ()):
        if "_id" in branch:
            return branch["_id"]["$in"]
    return []


def test_a_title_only_search_never_touches_the_threads():
    """הכרעת המשתמש: ב-MCP התגובות הולכות יחד עם הגוף. בלי ``search_content`` — אין שאילתה על
    ``note_threads``, אין ענף, ו-``searched_threads: false``."""
    notes, threads = _Notes(DOCS, []), _Threads([_row(NOTE)])

    out = _backend(notes, threads).search_notes(USER, query="מיגרציה", limit=10, is_admin=True)

    assert threads.pipelines == []
    assert _comment_ids(notes.searches[0]) == [] and out["searched_threads"] is False


def test_with_the_body_the_comments_are_searched_and_the_hit_says_where():
    """עם ``search_content`` — אותה מחט של הגוף, והפגיעה נושאת ``thread_match``: מזהה השרשור, הסטטוס
    והקטע. בלי הדגלים של החיתוך — סוכן קורא את השרשור כולו ב-``codekeeper_get_note``."""
    notes = _Notes(DOCS, [{"_id": NOTE, "board_id": "b1", "title": "פתק לוח"}])
    threads = _Threads([_row(NOTE)])

    out = _backend(notes, threads).search_notes(
        USER, query="מיגרציה", limit=10, is_admin=False, search_content=True, content_query="מיגרציה")

    assert threads.pipelines[0][0]["$match"]["user_id"] == USER
    assert _comment_ids(notes.searches[0]) == [NOTE]
    [hit] = out["notes"]
    assert hit["thread_match"] == {"thread_id": str(THREAD), "status": "resolved", "snippet": "קטע עם מיגרציה"}
    assert out["searched_threads"] is True


def test_a_repo_note_comment_stays_out_for_a_non_admin_before_the_capped_query():
    """קטע מתגובה הוא תוכן, ולכן הוא יוצא רק על פתק ש-``codekeeper_get_note`` היה מחזיר. פתק ריפו
    יורד **לפני** שאילתת הפתקים — הוא אינו בענף, ולכן אינו תופס מקום בתקרה ואינו נמצא דרך התגובה.
    ופתק ריפו שהגוף שלו תאם נשאר הפניה, כמו היום, בלי ``thread_match``. עוגן: פתק הלוח שנמצא באותה
    קריאה כן נושא את הקטע. נופל אם השער יושמט."""
    notes = _Notes(DOCS, [{"_id": NOTE, "board_id": "b1"},
                          {"_id": REPO_NOTE, "repo_name": "CodeBot", "repo_path": "app.py"}])
    threads = _Threads([_row(NOTE), _row(REPO_NOTE, snippet="סוד בתגובה")])

    out = _backend(notes, threads).search_notes(
        USER, query="מיגרציה", limit=10, is_admin=False, search_content=True, content_query="מיגרציה")

    assert _comment_ids(notes.searches[0]) == [NOTE]
    hits = {hit["id"]: hit for hit in out["notes"]}
    assert "thread_match" in hits[str(NOTE)]
    assert "thread_match" not in hits[str(REPO_NOTE)]
    assert "סוד בתגובה" not in repr(out)
    # השער קרא שדות יעד בלבד — לא גוף, לא תגובות.
    [(_flt, projection)] = notes.lookups
    assert "content" not in projection and set(projection) >= {"repo_name", "repo_path", "board_id"}


def test_an_admin_gets_the_repo_note_comment():
    """האדמין רואה פתק ריפו ב-``codekeeper_get_note``, ולכן גם את הקטע. בלי קריאה נוספת לשער."""
    notes = _Notes(DOCS, [{"_id": REPO_NOTE, "repo_name": "CodeBot", "repo_path": "app.py"}])
    threads = _Threads([_row(REPO_NOTE)])

    out = _backend(notes, threads).search_notes(
        USER, query="מיגרציה", limit=10, is_admin=True, search_content=True, content_query="מיגרציה")

    assert _comment_ids(notes.searches[0]) == [REPO_NOTE]
    assert out["notes"][0]["thread_match"]["thread_id"] == str(THREAD)
    assert notes.lookups == []


@pytest.mark.parametrize("given", ["true", 1, None])
def test_only_true_opens_the_repo_gate(given):
    """K12 §3: רק ``True`` ממש פותח — ערך "אמיתי" שאינו בוליאני נשאר סגור."""
    notes = _Notes(DOCS, [])
    threads = _Threads([_row(REPO_NOTE)])

    _backend(notes, threads).search_notes(
        USER, query="x", limit=10, is_admin=given, search_content=True, content_query="x")

    assert _comment_ids(notes.searches[0]) == []


def test_an_orphan_thread_does_not_reach_the_query_for_a_non_admin():
    """שרשור יתום (הפתק נמחק) — השער אינו מוצא את הפתק, והמזהה אינו נכנס לענף."""
    notes = _Notes(DOCS, [])
    threads = _Threads([_row(ORPHAN), _row(NOTE)])

    _backend(notes, threads).search_notes(
        USER, query="x", limit=10, is_admin=False, search_content=True, content_query="x")

    assert _comment_ids(notes.searches[0]) == [NOTE]


def test_a_database_failure_in_the_threads_search_still_answers_and_says_so():
    """הכרעת המשתמש: הפתקים חוזרים לפי השם והגוף, ו-``searched_threads: false`` לצד
    ``searched_content: true`` אומר שהתגובות לא נבדקו — סוכן שלא מצא פתק לא יסיק שהוא אינו קיים."""
    notes = _Notes(DOCS, [{"_id": NOTE, "board_id": "b1"}])
    threads = _Threads(error=OperationFailure("boom"))

    out = _backend(notes, threads).search_notes(
        USER, query="x", limit=10, is_admin=False, search_content=True, content_query="x")

    assert out["ok"] is True and out["count"] == 1
    assert out["searched_content"] is True and out["searched_threads"] is False
    assert _comment_ids(notes.searches[0]) == []


def test_a_bug_in_the_threads_search_is_not_labelled_unsearched():
    """R10: רק ``PyMongoError`` הוא "התגובות לא נבדקו". באג עולה."""
    notes = _Notes(DOCS, [])

    with pytest.raises(TypeError):
        _backend(notes, _Threads(error=TypeError("bug"))).search_notes(
            USER, query="x", limit=10, is_admin=False, search_content=True, content_query="x")
    assert notes.searches == []


class _Recorder:
    def __init__(self):
        self.kwargs = None

    def search_notes(self, user_id, **kwargs):
        self.kwargs = kwargs
        return {"ok": True, "notes": []}


@pytest.mark.parametrize(("given", "forwarded"), [(True, True), (False, False), ("true", False), (1, False)])
def test_the_handler_forwards_admin_only_when_it_is_true(given, forwarded):
    """ה-handler נקרא גם ישירות, בלי pydantic באמצע — ולכן רק ``True`` עובר כ-``True``."""
    b = _Recorder()
    handlers.search_notes(b, USER, query="x", is_admin=given, search_content=True)
    assert b.kwargs["is_admin"] is forwarded


def test_the_handler_has_no_default_for_admin():
    """K12 §3: קורא ששכח להחליט נופל בקריאה, ולא נופל לצד המתיר או לצד הסוגר בשקט."""
    with pytest.raises(TypeError):
        handlers.search_notes(_Recorder(), USER, query="x")
