"""טסטים לארבע ההשלמות ב-MCP: שיוך לאוסף, מפת פתקי ריפו, חיפוש תוכן, היסטוריה.

הכול הרמטי — fakes ידניים, בלי Mongo ובלי Flask, בתבנית
``test_mcp_notes_handlers.py``. **יעד הטסטים הוא שכבת ה-handlers**, ולכן
כל מה שנבדק כאן הוא הלוגיקה הטהורה: מה מגיע ל-backend, מה נחסם לפניו,
ואיזו שגיאה חוזרת. השאילתות עצמן נבדקות מול מונגו אמיתי בנפרד.
"""

import pytest

from mcp_server import handlers
from mcp_server.handlers import MAX_NOTE_CONTENT
from sticky_notes_target import (
    MAX_NOTE_TITLE,
    note_search_filter,
    repo_note_paths_pipeline,
    title_search_filter,
)

_OID = "a" * 24


class _Recorder:
    """Fake שמקליט kwargs ומחזיר תשובה שניתן להזריק."""

    def __init__(self, **returns):
        self.calls = []
        self.returns = returns

    def _record(self, name, user_id, kwargs):
        self.calls.append((name, user_id, dict(kwargs)))
        return self.returns.get(name, {"ok": True})

    def add_to_collection(self, user_id, *, collection_id, file_name, folder=None, note=None):
        return self._record("add_to_collection", user_id, {
            "collection_id": collection_id, "file_name": file_name,
            "folder": folder, "note": note,
        })

    def list_repo_note_paths(self, user_id, *, repo_name):
        return self._record("list_repo_note_paths", user_id, {"repo_name": repo_name})

    def search_notes(self, user_id, *, query, limit, is_admin, search_content=False, content_query=None,
                     include_archived=False):
        return self._record("search_notes", user_id, {
            "query": query, "limit": limit, "is_admin": is_admin, "search_content": search_content,
            "content_query": content_query, "include_archived": include_archived,
        })

    # ``for_note_view`` — הדמה הורחבה ולא עוקפה: הוא נרשם בצד (``views``), כך שצורת הרשומות
    # שהטסטים הישנים משווים לא זזה, וטסט שבודק את הבחירה של ה-handler קורא אותו משם.
    def get_note(self, user_id, *, note_id, with_version=False, for_note_view=False):
        self.views = getattr(self, "views", []) + [("get_note", for_note_view)]
        return self._record("get_note", user_id, {"note_id": note_id, "with_version": with_version})

    def update_note(self, user_id, *, note_id, fields, expected_content=None, for_note_view=False):
        self.views = getattr(self, "views", []) + [("update_note", for_note_view)]
        return self._record("update_note", user_id, {
            "note_id": note_id, "fields": dict(fields), "expected_content": expected_content,
        })

    def list_note_versions(self, user_id, *, note_id):
        return self._record("list_note_versions", user_id, {"note_id": note_id})

    def get_note_version(self, user_id, *, note_id, version):
        return self._record("get_note_version", user_id, {"note_id": note_id, "version": version})

    def repo_path_orphaned(self, *, repo_name, repo_path):
        self.calls.append(
            ("repo_path_orphaned", None, {"repo_name": repo_name, "repo_path": repo_path})
        )
        return self.returns.get("repo_path_orphaned", False)

    # שרשורי התגובות של ``get_note`` — נקראים אחרי הפתק, ולכן גם הם נרשמים ב-``calls``:
    # הטסטים שסופרים קריאות רואים את הסדר. ברירת המחדל: פתק בלי שרשורים.
    def note_threads(self, user_id, *, note_id):
        self.calls.append(("note_threads", user_id, {"note_id": note_id}))
        return self.returns.get("note_threads", [])

    def note_thread_comments(self, user_id, *, note_id, thread_ids, tail):
        self.calls.append(("note_thread_comments", user_id,
                           {"note_id": note_id, "thread_ids": list(thread_ids), "tail": tail}))
        return self.returns.get("note_thread_comments", {})

    @property
    def last(self):
        return self.calls[-1][2]


# ── 1. שיוך לאוסף ──────────────────────────────────────────────────────


@pytest.mark.parametrize("bad", ["", "   ", "not-an-oid", "a" * 23, "a" * 25, "ZZZ" + "a" * 21])
def test_an_invalid_collection_id_never_reaches_the_backend(bad):
    b = _Recorder()
    assert handlers.add_to_collection(b, 7, collection_id=bad, file_name="a.py") == {
        "ok": False, "error": "invalid_collection_id",
    }
    assert b.calls == []


def test_a_blank_file_name_never_reaches_the_backend():
    b = _Recorder()
    assert handlers.add_to_collection(b, 7, collection_id=_OID, file_name="  ")["error"] == (
        "missing_file_name"
    )
    assert b.calls == []


def test_the_file_name_is_trimmed_and_options_pass_through():
    b = _Recorder()
    handlers.add_to_collection(
        b, 7, collection_id=_OID, file_name="  a.py  ", folder="docs", note="hi"
    )
    assert b.last == {"collection_id": _OID, "file_name": "a.py", "folder": "docs", "note": "hi"}


# ── 2. מפת נתיבי פתקי הריפו ────────────────────────────────────────────


@pytest.mark.parametrize("bad", ["", "   ", "amirbiron/CodeBot"])
def test_an_invalid_repo_name_never_reaches_the_backend(bad):
    """אותה ולידציה כמו ``list_repo_notes`` — שם עם ``/`` לא יימצא לעולם."""
    b = _Recorder()
    assert handlers.list_repo_note_paths(b, 7, repo_name=bad) == {
        "ok": False, "error": "invalid_repo_name",
    }
    assert b.calls == []


def test_the_paths_pipeline_is_scoped_and_groups_without_touching_content():
    """הצינור חייב להישאר מפה: קיבוץ וספירה, בלי לגעת בגוף הפתק."""
    stages = repo_note_paths_pipeline("7", "CodeBot")
    assert stages[0]["$match"] == {"user_id": 7, "repo_name": "CodeBot"}
    assert stages[1]["$group"] == {"_id": "$repo_path", "count": {"$sum": 1}}
    assert "content" not in repr(stages)


def test_the_match_stage_is_the_prefix_of_the_existing_index():
    """‏``user_repo_idx`` הוא ``(user_id, repo_name, repo_path)`` — אפס אינדקסים חדשים."""
    assert list(repo_note_paths_pipeline(7, "r")[0]["$match"]) == ["user_id", "repo_name"]


# ── 3. חיפוש בתוכן ─────────────────────────────────────────────────────


def test_by_default_the_filter_asks_about_the_title_only():
    flt = note_search_filter(7, "x")
    assert "$or" not in flt and "content" not in flt
    assert flt == title_search_filter(7, "x")  # המעטפת אינה מוסיפה התנהגות


def test_with_the_flag_the_filter_also_asks_about_the_content():
    flt = note_search_filter(7, "x", search_content=True)
    clauses = flt["$or"]
    assert flt["user_id"] == 7
    assert {"title": {"$exists": True, "$regex": "x", "$options": "i"}} in clauses
    assert {"content": {"$regex": "x", "$options": "i"}} in clauses


def test_the_content_clause_does_not_require_a_title_to_exist():
    """הדגל קיים בשביל פתק בלי שם — תנאי ``$exists`` היה מוציא אותו החוצה."""
    content_clause = next(
        c for c in note_search_filter(7, "x", search_content=True)["$or"] if "content" in c
    )
    assert "$exists" not in content_clause["content"]


@pytest.mark.parametrize("needle", ["config.py", "a(", "a|b", "[x]", "a\\b", "x.*y"])
def test_both_predicates_escape_regex_metacharacters(needle):
    """‏``re.escape`` הוא חלק מהחוזה — ובשני הפרדיקטים, לא רק בראשון."""
    import re

    flt = note_search_filter(7, needle, search_content=True)
    for clause in flt["$or"]:
        field = "title" if "title" in clause else "content"
        assert clause[field]["$regex"] == re.escape(needle)


def test_the_filter_carries_a_separate_needle_per_field():
    """מחט השם קנונית, מחט התוכן גולמית — כל ענף עם המחט של היעד שלו."""
    import re

    flt = note_search_filter(7, "5 PR", search_content=True, content_needle="5   PR")
    title = next(c for c in flt["$or"] if "title" in c)
    content = next(c for c in flt["$or"] if "content" in c)
    assert title["title"]["$regex"] == re.escape("5 PR")
    assert content["content"]["$regex"] == re.escape("5   PR")


def test_an_empty_needle_omits_its_branch_instead_of_matching_everything():
    """רג'קס ריק תופס הכול — ענף ריק חייב להיעלם, לא להפוך לסופג-כול."""
    flt = note_search_filter(7, "", search_content=True, content_needle="body")
    assert "$or" not in flt and "title" not in flt
    assert flt["content"]["$regex"] == "body"


def test_two_empty_needles_raise_instead_of_building_a_broken_query():
    """‏``$or`` ריק נופל במונגו בשגיאה עמומה; כאן הוא נופל מוקדם וברור."""
    with pytest.raises(ValueError):
        note_search_filter(7, "", search_content=True, content_needle="")
    with pytest.raises(ValueError):
        note_search_filter(7, "")


@pytest.mark.parametrize(
    "needle, content_needle, search_content",
    [
        ("a\x00b", None, False),
        ("a\x00b", None, True),
        ("ok", "a\x00b", True),
        ("", "a\x00b", True),
        ("a\x00b", "ok", True),
    ],
)
def test_a_needle_that_cannot_become_a_regex_never_reaches_the_query(needle, content_needle, search_content):
    """NUL באחת המחטים — ``ValueError`` כאן, ולא ``$regex`` שהמסד דוחה ב-``BadValue``.

    נקודות הכניסה בודקות את השאילתה שהגיעה, אבל ``backend.search_notes`` מקבל מחט תוכן
    נפרדת (``content_query``), ולכן הבונה עצמו בודק כל מחט שהוא הופך ל-``$regex``.
    """
    with pytest.raises(ValueError):
        note_search_filter(7, needle, search_content=search_content, content_needle=content_needle)


def test_each_predicate_gets_the_needle_its_field_was_stored_with():
    """**מחט לכל יעד.** שם נשמר מכווץ; תוכן נשמר כפי שהוא.

    מחט אחת לשני הפרדיקטים שוברת בדיוק אחד מהם: מחט קנונית מפספסת תוכן
    רב-שורתי, ומחט גולמית מפספסת שם שנשמר מכווץ — כלומר הדלקת הדגל הייתה
    **מורידה** התאמות-שם במקום רק להוסיף התאמות-גוף, בלי שום שגיאה.
    """
    b = _Recorder()
    handlers.search_notes(b, 7, is_admin=False, query="a  b", search_content=True)
    assert b.last["query"] == "a b"           # מחט השם — קנונית
    assert b.last["content_query"] == "a  b"  # מחט התוכן — כפי שנכתב
    handlers.search_notes(b, 7, is_admin=False, query="שורה\nשנייה", search_content=True)
    assert b.last["query"] == "שורה שנייה"
    assert b.last["content_query"] == "שורה\nשנייה"


def test_without_the_flag_no_content_needle_is_sent():
    b = _Recorder()
    handlers.search_notes(b, 7, is_admin=False, query="a  b")
    assert b.last["query"] == "a b"
    assert b.last["content_query"] is None


def test_a_title_needle_too_long_for_any_title_is_dropped_not_fatal_in_content_mode():
    """שם ארוך מ-80 אינו קיים במסד; בענף התוכן זו סיבה להשמיט אותו, לא לדחות."""
    from sticky_notes_target import MAX_NOTE_TITLE

    b = _Recorder()
    long_q = "x" * (MAX_NOTE_TITLE + 1)
    res = handlers.search_notes(b, 7, is_admin=False, query=long_q, search_content=True)
    assert res["ok"] is True
    assert b.last["query"] == ""              # ענף השם הושמט
    assert b.last["content_query"] == long_q  # ענף התוכן חי


def test_control_characters_in_the_query_are_a_real_content_needle():
    """שאילתה של 81 תווי בקרה: מחט השם מושמטת (ארוכה מ-80), ומחט התוכן נשלחת כמו שהיא.

    תוכן פתק נשמר כמו שנשלח, כולל תווי בקרה, ולכן גם המחט אינה מנוקה. עד אוקטובר
    2026 הניקוי מחק אותם מהמחט, והשאילתה הזו נענתה ב-``empty_query``.
    """
    from sticky_notes_target import MAX_NOTE_TITLE

    b = _Recorder()
    query = "\x07" * (MAX_NOTE_TITLE + 1)
    res = handlers.search_notes(b, 7, is_admin=False, query=query, search_content=True)
    assert res["ok"] is True
    assert b.last["query"] == ""
    assert b.last["content_query"] == query


@pytest.mark.parametrize("query", ["", "   ", " \n\t "])
def test_a_query_of_whitespace_only_is_empty_query_in_both_modes(query):
    """ריקנות נבדקת על המחטים אחרי ``strip`` — אותו כלל של גוף הפתק."""
    for search_content in (False, True):
        b = _Recorder()
        res = handlers.search_notes(b, 7, is_admin=False, query=query, search_content=search_content)
        assert res == {"ok": False, "error": "empty_query"}
        assert b.calls == []


def test_a_query_with_a_nul_is_invalid_query_before_the_backend():
    """מונגו דוחה ``$regex`` עם NUL בחריגה — כאן זה ``invalid_query``, כמו בוובאפ.

    ``note_search_needle_error`` הוא הבדיקה המשותפת. עד אוקטובר 2026 הניקוי מחק את
    ה-NUL מהמחט, ולכן איש לא ראה את הדחייה של המסד.
    """
    for search_content in (False, True):
        b = _Recorder()
        res = handlers.search_notes(b, 7, is_admin=False, query="a\x00b", search_content=search_content)
        assert res == {"ok": False, "error": "invalid_query"}
        assert b.calls == []


def test_the_title_path_still_canonicalizes():
    b = _Recorder()
    handlers.search_notes(b, 7, is_admin=False, query="  5   PR \n ")
    assert b.last["query"] == "5 PR"
    assert b.last["search_content"] is False


def test_the_length_cap_follows_the_field_being_searched():
    """תקרת השם נגזרת משם אפשרי; היא אינה חלה על גוף הפתק."""
    b = _Recorder()
    long_needle = "x" * (MAX_NOTE_TITLE + 1)
    assert handlers.search_notes(b, 7, is_admin=False, query=long_needle)["error"] == "query_too_long"
    assert b.calls == []
    assert handlers.search_notes(b, 7, is_admin=False, query=long_needle, search_content=True)["ok"] is True
    assert handlers.search_notes(
        b, 7, is_admin=False, query="x" * (MAX_NOTE_CONTENT + 1), search_content=True
    )["error"] == "query_too_long"


# ── 4. היסטוריה ו-str_replace ──────────────────────────────────────────


def _with_note(body):
    return _Recorder(
        get_note={"ok": True, "note": {"id": _OID, "content": body}},
        update_note={"ok": True, "note": {"id": _OID, "content": "after"}},
    )


def test_a_replace_sends_only_the_new_body_and_reports_the_count():
    b = _with_note("alpha beta alpha")
    res = handlers.note_str_replace(
        b, 7, note_id=_OID, old_string="beta", new_string="gamma"
    )
    assert res["ok"] is True and res["replacements"] == 1
    assert b.last["fields"] == {"content": "alpha gamma alpha"}


def test_a_replace_guards_the_write_with_the_body_it_read():
    """‏read-modify-write בלי שער = שתי עריכות חופפות שהאחרונה מוחקת את הראשונה.

    הגוף שנקרא מועבר כ-``expected_content``; הדריסה מותנית בכך שהוא עדיין
    הגוף שבמסד, והמפסידה מקבלת ``conflict`` במקום ניצחון שקרי.
    """
    b = _with_note("alpha beta alpha")
    handlers.note_str_replace(b, 7, note_id=_OID, old_string="beta", new_string="gamma")
    assert b.last["expected_content"] == "alpha beta alpha"


def test_a_conflict_comes_back_with_a_retry_hint():
    b = _Recorder(
        get_note={"ok": True, "note": {"id": _OID, "content": "body"}},
        update_note={"ok": False, "error": "conflict"},
    )
    res = handlers.note_str_replace(b, 7, note_id=_OID, old_string="body", new_string="x")
    assert res["ok"] is False and res["error"] == "conflict"
    assert "re-read" in res["hint"]


def test_an_ambiguous_match_is_refused_with_the_count_and_a_hint():
    """אותם נוסחי שגיאה כמו ``edit_file`` — סוכן שלמד אחד מכיר את השני."""
    b = _with_note("x x")
    res = handlers.note_str_replace(b, 7, note_id=_OID, old_string="x", new_string="y")
    assert res == {
        "ok": False, "error": "ambiguous_match", "occurrences": 2,
        "hint": "pass a longer unique old_string, or set replace_all=true",
    }
    assert [c[0] for c in b.calls] == ["get_note"]  # לא נכתב דבר


def test_replace_all_lifts_the_refusal():
    b = _with_note("x x")
    res = handlers.note_str_replace(
        b, 7, note_id=_OID, old_string="x", new_string="y", replace_all=True
    )
    assert res["replacements"] == 2
    assert b.last["fields"] == {"content": "y y"}


@pytest.mark.parametrize(
    "old,new,err",
    [("", "y", "empty_old_string"), ("same", "same", "old_and_new_identical"), ("zz", "y", "no_match")],
)
def test_the_edit_errors_match_edit_file(old, new, err):
    b = _with_note("same body")
    assert handlers.note_str_replace(b, 7, note_id=_OID, old_string=old, new_string=new)[
        "error"
    ] == err


def test_an_edit_that_empties_the_note_is_refused():
    """פתק ריק אינו עדכון — זו מחיקה בתחפושת."""
    b = _with_note("only")
    assert handlers.note_str_replace(b, 7, note_id=_OID, old_string="only", new_string="")[
        "error"
    ] == "empty_content"
    assert [c[0] for c in b.calls] == ["get_note"]


def test_a_result_over_the_ceiling_that_is_not_only_whitespace_is_the_same_refusal_as_before():
    """``content_too_long`` עם ``max`` — בדיוק התשובה שהייתה לפני #3495, ושום דבר אינו נכתב.

    #3495 הקדים את הבדיקה לפני שהתוצאה נבנית (``max_size`` של ``_apply_edit``), ולא
    שינה את מה שהסוכן מקבל על תוצאה כזו: אותו קוד, אותו ``max``, ובלי שדות נוספים.
    (תוצאה של רווחים בלבד היא הקצה היחיד שהתשובה שלו השתנתה —
    ``test_whitespace_only_over_the_ceiling_is_content_too_long``.) ולכן הטסט עובר
    גם על הקוד שלפני התיקון — הוא מקבע את החוזה, והטסט על שיא ההקצאה
    (``test_a_note_replace_all_is_checked_before_its_result_is_built`` ב-
    ``tests/test_mcp_multi_edit.py``) מקבע את הרגע שבו הסירוב מגיע.
    """
    b = _with_note("a" * 100)
    res = handlers.note_str_replace(
        b, 7, note_id=_OID, old_string="a", new_string="b" * (MAX_NOTE_CONTENT // 100 + 1),
        replace_all=True,
    )
    assert res == {"ok": False, "error": "content_too_long", "max": MAX_NOTE_CONTENT}
    assert [c[0] for c in b.calls] == ["get_note"]


def test_a_result_exactly_at_the_ceiling_is_written_and_one_char_more_is_refused():
    """התקרה כוללת את עצמה: תוצאה באורך ``MAX_NOTE_CONTENT`` נכתבת, ותו אחד יותר נדחה.

    הגבול עבר מ-``len(new_body) > MAX_NOTE_CONTENT`` אחרי ההחלפה לחישוב מראש ב-
    ``_apply_edit``, ולכן כאן נבדק שהוא לא זז בתו: **המוטציה שחייבת להפיל אותו —
    ``>=`` במקום ``>`` בבדיקה החזויה**, או תקרה נמוכה מ-``MAX_NOTE_CONTENT``. (תקרה
    גבוהה ממנה אינה מפילה אותו — הרשת שאחרי ההחלפה עונה נכון — ואותה תופס הטסט על
    שיא ההקצאה.)
    """
    body = "x" + "c" * (MAX_NOTE_CONTENT - 10)

    at_cap = _with_note(body)
    res = handlers.note_str_replace(at_cap, 7, note_id=_OID, old_string="x", new_string="y" * 10)
    assert res["ok"] is True, res
    assert len(at_cap.last["fields"]["content"]) == MAX_NOTE_CONTENT

    over = _with_note(body)
    res = handlers.note_str_replace(over, 7, note_id=_OID, old_string="x", new_string="y" * 11)
    assert res == {"ok": False, "error": "content_too_long", "max": MAX_NOTE_CONTENT}
    assert [c[0] for c in over.calls] == ["get_note"]


def test_whitespace_only_over_the_ceiling_is_content_too_long():
    """הכרעה ב-#3495: תוצאה של רווחים בלבד שארוכה מהתקרה — ``content_too_long``.

    עד התיקון היא הייתה ``empty_content``, כי בדיקת הריקות רצה לפני בדיקת האורך, ושתיהן
    רצו על תוצאה שכבר נבנתה. עכשיו האורך נבדק לפני שהתוצאה קיימת, ולכן הוא ראשון. שני
    הסירובים אינם כותבים דבר, ומתחת לתקרה רווחים בלבד הם עדיין ``empty_content``.
    """
    over = _with_note("a" * 100)
    res = handlers.note_str_replace(
        over, 7, note_id=_OID, old_string="a", new_string=" " * (MAX_NOTE_CONTENT // 100 + 1),
        replace_all=True,
    )
    assert res == {"ok": False, "error": "content_too_long", "max": MAX_NOTE_CONTENT}
    assert [c[0] for c in over.calls] == ["get_note"]

    under = _with_note("a" * 100)
    res = handlers.note_str_replace(
        under, 7, note_id=_OID, old_string="a", new_string=" ", replace_all=True
    )
    assert res == {"ok": False, "error": "empty_content"}
    assert [c[0] for c in under.calls] == ["get_note"]


def test_old_and_new_string_are_used_as_sent_like_edit_file():
    """``old_string`` ו-``new_string`` כמו שנשלחו, כמו ב-``edit_file``.

    הגוף נשמר כמו שנשלח, ולכן אין צורה אחרת להשוות אליה: CRLF תופס גוף שנשמר עם
    CRLF ולא גוף עם ``\\n`` בלבד, ו-``&amp;`` ב-``new_string`` נכתב כ-``&amp;``. עד
    אוקטובר 2026 שניהם עברו קיפול CRLF ו-``html.unescape``.
    """
    crlf = _with_note("a\r\nb &amp; c")
    res = handlers.note_str_replace(crlf, 7, note_id=_OID, old_string="a\r\nb", new_string="x &lt;y&gt;")
    assert res["ok"] is True, res
    assert crlf.last["fields"] == {"content": "x &lt;y&gt; &amp; c"}

    lf = _with_note("a\nb")
    res = handlers.note_str_replace(lf, 7, note_id=_OID, old_string="a\r\nb", new_string="c")
    assert res == {"ok": False, "error": "no_match"}
    assert [c[0] for c in lf.calls] == ["get_note"]


def test_the_write_verdict_of_the_backend_reaches_the_agent():
    """``stored_as_sent`` ו-``content_diff`` עוברים כמו שה-backend מדד אותם.

    ה-handler אינו מחשב אותם: הם מהמסמך שהכתיבה השאירה (``ProductionBackend.update_note``).
    """
    diff = {"line": 1, "offset_bytes": 0}
    b = _Recorder(
        get_note={"ok": True, "note": {"id": _OID, "content": "alpha"}},
        update_note={
            "ok": True, "note": {"id": _OID, "content": "beta", "content_sha256": "h"},
            "stored_as_sent": False, "content_diff": diff,
        },
    )
    res = handlers.note_str_replace(b, 7, note_id=_OID, old_string="alpha", new_string="beta")
    assert res == {
        "ok": True, "replacements": 1,
        "note": {"id": _OID, "content": "beta", "content_sha256": "h"},
        "stored_as_sent": False, "content_diff": diff,
    }


def test_a_missing_note_never_reaches_the_write():
    b = _Recorder(get_note={"ok": False, "error": "not_found"})
    assert handlers.note_str_replace(b, 7, note_id=_OID, old_string="a", new_string="b")[
        "error"
    ] == "not_found"
    assert [c[0] for c in b.calls] == ["get_note"]


@pytest.mark.parametrize("bad", ["", "nope", "a" * 23])
def test_every_note_id_gate_rejects_before_the_backend(bad):
    b = _Recorder()
    for res in (
        handlers.note_str_replace(b, 7, note_id=bad, old_string="a", new_string="b"),
        handlers.list_note_versions(b, 7, note_id=bad),
        handlers.get_note_version(b, 7, note_id=bad, version=1),
        handlers.get_note(b, 7, note_id=bad, is_admin=True),
    ):
        assert res == {"ok": False, "error": "invalid_note_id"}
    assert b.calls == []


@pytest.mark.parametrize("bad", [0, -1, "x", None])
def test_an_invalid_version_number_never_reaches_the_backend(bad):
    b = _Recorder()
    assert handlers.get_note_version(b, 7, note_id=_OID, version=bad)["error"] == "invalid_version"
    assert b.calls == []


def test_the_version_number_is_coerced_to_int():
    b = _Recorder()
    handlers.get_note_version(b, 7, note_id=_OID, version="3")
    assert b.last["version"] == 3


# ── 5. קריאת פתק בודד — ``get_note`` ─────────────────────────────────────
#
# יעד הטסטים כאן הוא ה-handler: מה מגיע ל-backend, מה נחסם לפניו, ואיזו
# תשובה חוזרת. השאילתות עצמן — הבעלות במסנן, הגוף המאוחסן, מספר הגרסה —
# ב-``test_mcp_notes_handlers.py`` על סטאבים של אוספים.

_BOARD = "b" * 24


def _board_note(**over):
    """תשובת ``backend.get_note`` לפתק לוח, בצורה ש-``ProductionBackend`` מחזיר."""
    out = {
        "ok": True,
        "note": {
            "id": _OID, "content": 'a "b"', "title": "t", "board_id": _BOARD,
            "repo_name": None, "repo_path": None, "content_sha256": "sha-of-the-board-body",
        },
        "version": 1,
        "target": "board",
        "board_id": _BOARD,
    }
    out.update(over)
    return out


def _repo_note(**over):
    """פתק ריפו בצורה ש-``ProductionBackend.get_note`` מחזיר: **היעד רק מחוץ ל-``note``** (``target``,
    ``repo_name``, ``repo_path``), ובלי שדות שאין להם ערך. דמה שמחזיקה את שדות הריפו גם בתוך ``note`` —
    הצורה של לפני נובמבר 2026 — הייתה מעבירה בדיקת יתמות שקוראת רק מתוך ``note``, שבייצור מקבלת שם ונתיב
    ריקים ומסמנת כל פתק ריפו כמיותם (``handlers._note_location``)."""
    out = {
        "ok": True,
        "note": {"id": _OID, "content": "secret", "content_sha256": "sha-of-the-repo-body"},
        "version": 1,
        "target": "repo",
        "repo_name": "CodeBot",
        "repo_path": "a.py",
    }
    out.update(over)
    return out


def test_a_missing_note_is_not_found_and_nothing_else_is_asked():
    b = _Recorder(get_note={"ok": False, "error": "not_found"})

    res = handlers.get_note(b, 7, note_id=_OID, is_admin=True)

    assert res == {"ok": False, "error": "not_found"}
    assert [c[0] for c in b.calls] == ["get_note"]


@pytest.mark.parametrize("flag", [False, None, 0, 1, "yes", "True"])
def test_a_repo_note_is_not_found_for_anyone_but_a_real_admin(flag):
    """פתק ריפו למי שאינו אדמין הוא ``not_found`` — לא סירוב שמגלה שהמזהה קיים.

    אותו שער של ``list_repo_notes``, רק שכאן הוא נסגר בשקט: ``require_admin``
    זורק "admin_only", וזה היה אומר לקורא שהפתק קיים ורק חסום לו.

    **ורק ``True`` ממש פותח את השער** (``is_admin is True``): ערך "אמיתי"
    שאינו בוליאני נשאר סגור, כמו ``_declares_write``. שתי מוטציות מפילות
    את הטסט: הסרת השער ב-``handlers.get_note`` — ואז ``secret`` חוזר;
    ו-``if not is_admin`` במקום ``is not True`` — ואז ``1`` ו-``"yes"``
    פותחים אותו.
    """
    b = _Recorder(get_note=_repo_note())

    res = handlers.get_note(b, 7, note_id=_OID, is_admin=flag)

    assert res == {"ok": False, "error": "not_found"}
    assert "secret" not in str(res)
    # אחרי הסירוב לא נשאלת אף שאלה נוספת — לא גרסה ולא יתמות.
    assert [c[0] for c in b.calls] == ["get_note"]


def test_a_half_repo_document_is_gated_like_a_repo_note():
    """מסמך שנושא חצי יעד ריפו בלבד (``target: "unknown"``) נשאר מאחורי השער.

    ``build_note_target`` אינו מייצר כזה, אבל השער נגזר ממה שהמסמך נושא ולא
    ממה שהכותב היה אמור לכתוב: כל שדה ריפו הופך את הפתק לריפו לעניין
    ההרשאה. נופל אם השער יבדוק ``target == "repo"`` בלבד.
    """
    half = {
        "ok": True,
        "note": {
            "id": _OID, "content": "secret", "title": None, "board_id": None,
            "repo_name": "CodeBot", "repo_path": None,
        },
        "target": "unknown",
    }
    b = _Recorder(get_note=half)

    assert handlers.get_note(b, 7, note_id=_OID, is_admin=False) == {
        "ok": False, "error": "not_found",
    }
    assert handlers.get_note(b, 7, note_id=_OID, is_admin=True)["ok"] is True


def test_a_repo_note_is_readable_by_the_admin_with_its_target_and_orphan_state():
    b = _Recorder(get_note=_repo_note(version=3), repo_path_orphaned=True)

    res = handlers.get_note(b, 7, note_id=_OID, is_admin=True)

    assert res["ok"] is True
    assert res["note"]["content"] == "secret"
    # היעד בדיוק בארגומנטים ש-``list_repo_notes`` דורש — מוסכמת החיפוש.
    assert (res["target"], res["repo_name"], res["repo_path"]) == ("repo", "CodeBot", "a.py")
    assert res["version"] == 3
    assert res["orphaned"] is True
    # והיתמות נשאלת על אותו זוג בדיוק — אחרי הקריאה של הפתק, ולפני השרשורים.
    assert [c[0] for c in b.calls] == ["get_note", "repo_path_orphaned", "note_threads"]
    assert b.calls[1] == (
        "repo_path_orphaned", None, {"repo_name": "CodeBot", "repo_path": "a.py"},
    )


def test_a_live_repo_path_carries_no_orphaned_key():
    """``orphaned`` מופיע רק כשהוא אמת — כמו ב-``list_repo_notes``, ולא כ-``false``."""
    b = _Recorder(get_note=_repo_note(), repo_path_orphaned=False)

    assert "orphaned" not in handlers.get_note(b, 7, note_id=_OID, is_admin=True)


def test_a_board_note_needs_no_admin_and_asks_no_orphan_question():
    """הגוף והגרסה מגיעים **מקריאה אחת** של ה-backend (``with_version=True``) —
    לא משתי קריאות שה-handler מרכיב, כי בין שתיים כאלה ``update_note`` יכול
    להצמיד לגוף הישן את המספר של החדש (נתפס בסקירה של #3456)."""
    b = _Recorder(get_note=_board_note(version=1))

    res = handlers.get_note(b, 7, note_id=_OID, is_admin=False)

    assert res["ok"] is True
    assert (res["target"], res["board_id"]) == ("board", _BOARD)
    assert res["version"] == 1
    assert "orphaned" not in res
    # השרשורים נקראים **אחרי** הקריאה התחומה ומחוץ לה — לא בתוך הלולאה החוזרת שלה.
    assert [c[0] for c in b.calls] == ["get_note", "note_threads"]
    assert b.calls[0][2] == {"note_id": _OID, "with_version": True}


def test_a_file_note_carries_the_file_name_the_list_tool_takes():
    b = _Recorder(get_note={
        "ok": True,
        "note": {
            "id": _OID, "content": "x", "title": None, "board_id": None,
            "repo_name": None, "repo_path": None,
        },
        "target": "file", "file_name": "notes.md", "file_id": "f" * 24,
    })

    res = handlers.get_note(b, 7, note_id=_OID, is_admin=False)

    assert (res["target"], res["file_name"], res["file_id"]) == ("file", "notes.md", "f" * 24)


def test_the_body_and_its_hash_pass_through_untouched():
    """``note.content`` ו-``note.content_sha256`` חוזרים בדיוק כמו שה-backend נתן אותם.

    ה-backend מחזיר את הגוף כמו שהוא שמור (``_as_note_hashed``), וה-handler אינו
    מפענח ואינו מחליף דבר. עד אוקטובר 2026 ה-handler החליף כאן את הגוף ב-
    ``stored_content``, כי כלי הרשימה פענחו ישויות.
    """
    note = {**_board_note()["note"], "content": 'a &quot;b&quot; &amp;copy=1'}
    b = _Recorder(get_note=_board_note(note=note))

    res = handlers.get_note(b, 7, note_id=_OID, is_admin=False)

    assert res["note"]["content"] == 'a &quot;b&quot; &amp;copy=1'
    assert res["note"]["content_sha256"] == "sha-of-the-board-body"


def test_a_non_string_stored_body_keeps_the_list_tools_shape():
    """אף כותב אינו שומר גוף שאינו מחרוזת; אם יש כזה, הכלי מציג אותו בדיוק
    כמו כלי הרשימה במקום להמציא לו מחרוזת."""
    note = {**_board_note()["note"], "content": None}
    b = _Recorder(get_note=_board_note(note=note))

    assert handlers.get_note(b, 7, note_id=_OID, is_admin=False)["note"]["content"] is None


def test_the_version_is_the_number_the_backend_reports():
    b = _Recorder(get_note=_board_note(version=4))

    assert handlers.get_note(b, 7, note_id=_OID, is_admin=False)["version"] == 4


def test_an_empty_body_carries_a_null_version_not_a_made_up_one():
    """גוף ריק אינו מצולם לעולם, ולכן אין מספר שיחזיר אותו — ``null``, לא ``1``."""
    note = {**_board_note()["note"], "content": ""}
    b = _Recorder(get_note=_board_note(note=note, version=None))

    res = handlers.get_note(b, 7, note_id=_OID, is_admin=False)

    assert "version" in res and res["version"] is None


def test_a_conflict_from_the_bracketed_read_passes_through_with_its_hint():
    """פתק שזז ברצף בין קריאת הגוף לקריאת ההיסטוריה חוזר כ-``conflict`` —
    עם הרמז של ה-backend, ובלי תוכן."""
    b = _Recorder(get_note={
        "ok": False, "error": "conflict",
        "hint": "the note is being edited right now — read it again",
    })

    res = handlers.get_note(b, 7, note_id=_OID, is_admin=True)

    assert res == {
        "ok": False, "error": "conflict",
        "hint": "the note is being edited right now — read it again",
    }


def test_an_uppercase_note_id_reaches_every_backend_in_its_canonical_form():
    """``_NOTE_ID_RE`` מקבל הקסה גדולה; ``sticky_note_versions.note_id`` מחזיק
    את ``str(ObjectId)`` — תמיד קטנה. מזהה גדול עבר את השער ומצא את הפתק,
    ואז חיפש היסטוריה שלעולם לא תימצא (נתפס בסקירה של #3456). אותה מלכודת
    של ``_canonical_board_id``. נופל אם ``_clean_note_id`` יחזור ל-``.strip()``.
    """
    loud = _OID.upper()
    b = _Recorder(get_note={"ok": False, "error": "not_found"})

    handlers.get_note(b, 7, note_id=loud, is_admin=True)
    handlers.note_str_replace(b, 7, note_id=loud, old_string="a", new_string="b")
    handlers.list_note_versions(b, 7, note_id=loud)
    handlers.get_note_version(b, 7, note_id=loud, version=1)
    handlers.update_note(b, 7, note_id=loud, content="x")

    assert [c[0] for c in b.calls] == [
        "get_note", "get_note", "list_note_versions", "get_note_version", "update_note",
    ]
    assert all(c[2]["note_id"] == _OID for c in b.calls)
