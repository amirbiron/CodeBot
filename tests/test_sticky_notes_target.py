"""בדיקות ל-``sticky_notes_target`` — האילוץ "בדיוק אחד" ותקרת הפתקים.

המודול טהור, ולכן הבדיקות כאן לא נוגעות ב-Flask, ב-pymongo ובשום stub. זה
בדיוק מה שהמודול נועד לאפשר: את הכלל שקובע לאיזה משטח פתק שייך אפשר לבדוק
בלי להרים אפליקציה.
"""

import pytest

from sticky_notes_target import (
    DEFAULT_BOARD_MODE,
    MAX_NOTES_PER_REPO_FILE,
    NOTE_MODES,
    ONE_TITLE_PER_REPO_FILE_INDEX,
    NoteQuotaError,
    NoteTargetError,
    board_notes_filter,
    build_note_target,
    check_note_quota,
    file_notes_filter,
    is_valid_mode,
    normalize_mode,
    NOTE_TARGET_REF_FIELDS,
    mirrored_repo_names,
    normalize_repo_path,
    note_target_ref,
    repo_file_exists,
    repo_notes_filter,
    title_search_filter,
    validate_note_target,
)


# -- validate_note_target --

def test_both_targets_is_rejected():
    """פתק ששייך גם לקובץ וגם ללוח אינו חוקי — אין לו מקום אחד."""
    with pytest.raises(NoteTargetError):
        validate_note_target({"file_id": "abc", "board_id": "xyz"})


def test_no_target_is_rejected():
    """פתק בלי משטח אינו נראה בשום מקום בממשק. עדיף שייכשל בכתיבה."""
    with pytest.raises(NoteTargetError):
        validate_note_target({})


def test_blank_string_counts_as_empty():
    """``''`` ורווחים אינם יעד.

    זה לא תיאורטי: ``_as_note_response`` מחזיר ``str(doc.get('file_id', ''))``,
    כלומר מחרוזת ריקה היא ערך שבאמת מסתובב במערכת, ו-``set_note_reminder``
    כותב אותה למסמך התזכורת.
    """
    with pytest.raises(NoteTargetError):
        validate_note_target({"file_id": "   ", "board_id": ""})


def test_exactly_one_target_passes():
    validate_note_target({"file_id": "abc"})
    validate_note_target({"board_id": "xyz"})


# -- build_note_target --

def test_build_runs_validation_before_returning():
    """הבנאי אינו יכול להחזיר מסמך לא חוקי — גם לא כשלא הועבר לו כלום."""
    with pytest.raises(NoteTargetError):
        build_note_target()
    with pytest.raises(NoteTargetError):
        build_note_target(file_id="abc", board_id="xyz")


def test_build_file_target_carries_scope_fields():
    target = build_note_target(file_id="abc", scope_id="user:1:file:deadbeef", file_name="a.md")
    assert target == {
        "file_id": "abc",
        "scope_id": "user:1:file:deadbeef",
        "file_name": "a.md",
    }


def test_build_file_target_omits_empty_scope_fields():
    """בדיוק כמו הראוט היום: ``scope_id``/``file_name`` נכתבים רק אם נפתרו."""
    assert build_note_target(file_id="abc") == {"file_id": "abc"}


def test_build_board_target_is_minimal():
    assert build_note_target(board_id="b1") == {"board_id": "b1"}


def test_board_target_rejects_file_metadata():
    """``scope_id``/``file_name`` הם מושגים של קובץ.

    השלמה שקטה שלהם על פתק לוח הייתה מכניסה אותו לשאילתת הקובץ — כלומר פתק
    שמופיע בשני מקומות. עדיף להיכשל אצל הקורא.
    """
    with pytest.raises(NoteTargetError):
        build_note_target(board_id="b1", scope_id="user:1:file:deadbeef")
    with pytest.raises(NoteTargetError):
        build_note_target(board_id="b1", file_name="a.md")


# -- filters --

def test_file_filter_matches_the_existing_route_shape():
    """צורת השאילתה זהה למה שהראוט בנה בידיים, כולל סדר הענפים."""
    assert file_notes_filter(7, "user:7:file:abc", ["id1", "id2"]) == {
        "user_id": 7,
        "$or": [{"scope_id": "user:7:file:abc"}, {"file_id": {"$in": ["id1", "id2"]}}],
    }


def test_file_filter_falls_back_to_file_id_without_scope():
    assert file_notes_filter(7, None, [], file_id="f1") == {"user_id": 7, "file_id": "f1"}


def test_board_filter_is_direct():
    """בלי ``$or`` ובלי ``code_snippets`` — שאילתה אחת על אינדקס אחד."""
    assert board_notes_filter(7, "b1") == {"user_id": 7, "board_id": "b1"}


def test_filters_cannot_catch_each_others_notes():
    """אין דליפה בין הכיוונים — וזו הסיבה שלא נדרש שומר נוסף בראוטים.

    פתק לוח לא נושא ``scope_id`` ולא ``file_id``, ושלושת הענפים של שאילתת
    הקובץ דורשים אחד מהם. פתק קובץ לא נושא ``board_id``.
    """
    file_q = file_notes_filter(7, "user:7:file:abc", ["id1"])
    board_q = board_notes_filter(7, "b1")

    board_note = {"user_id": 7, "board_id": "b1"}
    file_note = {"user_id": 7, "file_id": "id1", "scope_id": "user:7:file:abc"}

    # שאילתת הקובץ אינה נוגעת בפתק לוח: אף ענף ב-$or אינו מזכיר שדה שקיים בו
    assert all(key not in board_note for clause in file_q["$or"] for key in clause)
    # ושאילתת הלוח אינה נוגעת בפתק קובץ: היא דורשת board_id שאין לו
    assert "board_id" in board_q
    assert "board_id" not in file_note


# -- modes --

def test_default_mode_is_surface():
    """ברירת המחדל בלוח היא הצמדה למשטח — הלוח *הוא* המשטח."""
    assert DEFAULT_BOARD_MODE == "surface"
    assert normalize_mode(None) == "surface"
    assert normalize_mode("") == "surface"


def test_unknown_mode_falls_back_but_is_not_valid():
    """``normalize_mode`` סלחני לקלט משתמש; ``is_valid_mode`` הוא זה שדוחה 400."""
    assert normalize_mode("nonsense") == "surface"
    assert is_valid_mode("nonsense") is False
    assert is_valid_mode("screen") is True


def test_anchored_is_reserved_but_recognized():
    """``anchored`` שמור לפתקי קבצים כשיעברו לשדה אמיתי.

    הוא ברשימה מראש כדי שהמעבר לא ידרוש שינוי שם של ערך קיים.
    """
    assert "anchored" in NOTE_MODES
    assert is_valid_mode("anchored") is True


# -- check_note_quota --

def test_quota_blocks_at_cap():
    with pytest.raises(NoteQuotaError):
        check_note_quota(200, 200)


def test_quota_allows_below_cap():
    check_note_quota(199, 200)


def test_admin_is_exempt():
    check_note_quota(10_000, 200, is_admin=True)


def test_failed_count_is_rejected_not_waved_through():
    """כשל ספירה ⇒ דחייה.

    ``mcp_server/backend`` עושה כאן את ההפך: ``existing = 0`` בכשל, כלומר
    התקרה נפתחת לרווחה בדיוק כשהמסד מתקשה. הבדיקה הזו נופלת אם מעתיקים את
    ההתנהגות ההיא לכאן.
    """
    with pytest.raises(NoteQuotaError):
        check_note_quota(None, 200)


def test_admin_exempt_even_when_count_failed():
    """הפטור קודם לכל בדיקה אחרת — אדמין לא נחסם בגלל מסד שמתקשה."""
    check_note_quota(None, 200, is_admin=True)


# ---------- נרמול שם פתק ----------


def test_title_is_trimmed_and_collapsed_to_one_line():
    from sticky_notes_target import normalize_note_title

    assert normalize_note_title("  רשימת   מטלות \n שנייה ") == "רשימת מטלות שנייה"


def test_blank_title_means_no_title():
    from sticky_notes_target import normalize_note_title

    assert normalize_note_title("") == ""
    assert normalize_note_title("   \t\n ") == ""
    assert normalize_note_title(None) == ""


def test_title_is_capped():
    from sticky_notes_target import MAX_NOTE_TITLE, normalize_note_title

    assert len(normalize_note_title("א" * 500)) == MAX_NOTE_TITLE


@pytest.mark.parametrize(
    "value",
    [["a", "b"], {"x": 1}, 42, 3.5, True, object()],
)
def test_only_a_string_can_be_a_title(value):
    """**ייצוג פייתון פנימי לא נכנס למסד כשם פתק.**

    ``str(value)`` על גוף JSON שרירותי הופך ``["a", "b"]`` למחרוזת
    ``"['a', 'b']"`` — שם מעוות שנשמר, מוצג למשתמש, ותופס מקום באינדקס
    הייחודי. כל טיפוס שאינו ``str`` נחשב "אין שם", כמו מחרוזת ריקה.

    נופלת אם הנרמול חוזר ל-``str(value or "")``.
    """
    from sticky_notes_target import normalize_note_title

    assert normalize_note_title(value) == ""


# -- יעד שלישי: קובץ בריפו ממורר --

def test_repo_target_is_accepted():
    """הזוג ``(repo_name, repo_path)`` הוא יעד חוקי, בדיוק כמו קובץ או לוח."""
    validate_note_target({"repo_name": "CodeBot", "repo_path": "webapp/app.py"})


@pytest.mark.parametrize(
    "doc",
    [
        {"repo_name": "CodeBot"},
        {"repo_path": "webapp/app.py"},
        {"repo_name": "CodeBot", "repo_path": "   "},
    ],
)
def test_half_a_repo_target_is_rejected(doc):
    """חצי יעד אינו יעד.

    ``repo_name`` בלי ``repo_path`` אינו מזהה קובץ, ו-``repo_path`` בלי
    ``repo_name`` אינו יודע באיזה ריפו. שניהם היו מייצרים פתק שלא נמצא
    בשום שאילתה — בדיוק המצב שנעלם בשקט.

    נופלת אם הזיהוי מסתפק בשדה אחד מהשניים.
    """
    with pytest.raises(NoteTargetError):
        validate_note_target(doc)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"repo_name": "CodeBot", "repo_path": "a.py", "file_id": "abc"},
        {"repo_name": "CodeBot", "repo_path": "a.py", "board_id": "b1"},
    ],
)
def test_repo_target_cannot_combine_with_other_targets(kwargs):
    """יעד ריפו + יעד אחר = שני מקומות לפתק אחד.

    נופלת אם המעבר לטרנרי לא נעשה והזיהוי נשאר בינארי.
    """
    with pytest.raises(NoteTargetError):
        build_note_target(**kwargs)


def test_repo_target_rejects_file_metadata():
    """``scope_id``/``file_name`` הם מושגים של קובץ CodeKeeper, לא של ריפו.

    זו בדיוק ההפרה שהכלל התכונתי תופס בלי שמישהו ימנה אותה מראש: השדה
    שייך לסוג ``file``, והסוג שנבחר הוא ``repo``.
    """
    with pytest.raises(NoteTargetError):
        build_note_target(repo_name="CodeBot", repo_path="a.py", scope_id="user:1:file:dead")
    with pytest.raises(NoteTargetError):
        build_note_target(repo_name="CodeBot", repo_path="a.py", file_name="a.md")


def test_build_repo_target_normalizes_on_write():
    """הנורמליזציה רצה **בכתיבה**, לא רק בקריאה."""
    assert build_note_target(repo_name="CodeBot", repo_path="/webapp//app.py") == {
        "repo_name": "CodeBot",
        "repo_path": "webapp/app.py",
    }


# -- נורמליזציית נתיב --

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("webapp/app.py", "webapp/app.py"),
        ("/webapp/app.py", "webapp/app.py"),
        ("webapp//app.py", "webapp/app.py"),
        ("webapp\\app.py", "webapp/app.py"),
        ("./webapp/app.py", "webapp/app.py"),
        ("webapp/../webapp/app.py", "webapp/app.py"),
        ("  webapp/app.py  ", "webapp/app.py"),
    ],
)
def test_repo_path_normalizes_to_repo_files_form(raw, expected):
    """**היעד הוא הצורה ש-``repo_files.path`` שומר**, לא "עקביות פנימית".

    ``services/code_indexer.py`` שומר את הנתיב כפי שהוא מגיע מ-git —
    לוכסנים קדימה, בלי ``/`` מוביל. גילוי היתומים משווה מול המניפסט הזה,
    ולכן כל צורה אחרת מסמנת קובץ קיים כמיותם.

    ``..`` פנימי **נפתר** (הוא נתיב לגיטימי בתוך הריפו); רק בריחה מעל
    השורש נפסלת — ראו הטסט הבא.

    נופלת אם ההסרה של ``/`` המוביל או כיווץ הלוכסנים מושמטים.
    """
    assert normalize_repo_path(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["../etc/passwd", "..", "/../x", "a/../../b", "", "   ", None, "/", "."],
)
def test_repo_path_rejects_escape_above_root(raw):
    """בריחה מעל שורש הריפו נדחית ל-``""``.

    **``/../x`` הוא המקרה שמצדיק את המימוש הידני:** ``posixpath.normpath``
    פותר ``/..`` אל השורש ומחזיר ``x`` — בריחה שנראית תמימה אחרי נרמול.
    לכן החריגה נבדקת בזמן הפתרון, כשעדיין ידוע שירדנו מתחת לשורש.

    ובזכות הדחייה הפתק גם לא נוצר: ``repo_path`` ריק הוא יעד חצוי.

    נופלת אם מנרמלים קודם ובודקים ``..`` אחר כך.
    """
    assert normalize_repo_path(raw) == ""


def test_note_written_unnormalized_is_found():
    """**הטסט המרכזי של הנורמליזציה: שני הקצוות מתכנסים.**

    פתק שנכתב עם נתיב לא-מנורמל חייב להימצא בשאילתה שנבנית מכל צורה
    שקולה. אחרת השאילתה רצה, מחזירה אפס, ולא זורקת כלום — הכשל השקט
    הקלאסי.

    נופלת אם הנורמליזציה מופעלת רק בצד אחד.
    """
    written = build_note_target(repo_name="CodeBot", repo_path="/docs//guide.rst")
    for lookup in ("/docs//guide.rst", "docs/guide.rst", "./docs/guide.rst"):
        q = repo_notes_filter(7, "CodeBot", lookup)
        assert q["repo_path"] == written["repo_path"]
        assert q["repo_name"] == written["repo_name"]


# -- אי-דליפה בשלושה כיוונים --

def test_no_leak_between_the_three_filters():
    """שאילתה של סוג אחד אינה תופסת פתק מסוג אחר.

    פתק ריפו אין לו ``file_id``/``scope_id``/``board_id``, ופתק קובץ/לוח
    אין לו ``repo_name`` — ולכן אין דליפה ולא נדרש שומר. הטסט מקבע את
    המסקנה, כדי שאם מישהו יוסיף ברירת מחדל לשדה כלשהו — היא תיפול.
    """
    repo_note = build_note_target(repo_name="CodeBot", repo_path="a.py")
    file_note = build_note_target(file_id="abc")
    board_note = build_note_target(board_id="b1")

    repo_q = repo_notes_filter(7, "CodeBot", "a.py")
    file_q = file_notes_filter(7, "user:1:file:dead", ["abc"])
    board_q = board_notes_filter(7, "b1")

    assert set(repo_q) == {"user_id", "repo_name", "repo_path"}
    assert "repo_name" not in file_note and "repo_name" not in board_note
    assert "board_id" in board_q and "board_id" not in repo_note
    assert "$or" in file_q
    assert "file_id" not in repo_note and "scope_id" not in repo_note


# -- מכסה: הקבוע שלא היה נאכף --

def test_repo_file_cap_rejects_at_the_limit():
    """התנהגות הגבול של ``check_note_quota`` עצמה: בתקרה ⇒ דחייה.

    זהו טסט **יחידה** על הפונקציה בלבד — הוא אינו קורא ל-``create_repo_note``
    ואינו מאמת שהראוט מעביר ``is_admin=False``. את חוזה הפטור-לאדמין דרך
    הצרכן האמיתי אוכף ``test_repo_file_cap_is_enforced_even_for_admin``
    ב-``tests/test_sticky_notes_repo_api.py``.
    """
    with pytest.raises(NoteQuotaError):
        check_note_quota(MAX_NOTES_PER_REPO_FILE, MAX_NOTES_PER_REPO_FILE, is_admin=False)


def test_repo_quota_fail_closed_on_count_error():
    """כשל ספירה נסגר ולא נפתח — גם כאן, ועם ``is_admin=False``.

    (עם ``is_admin=True`` הטסט היה עובר בלי לבדוק כלום: הפטור מקדים את
    בדיקת ה-``None``.)
    """
    with pytest.raises(NoteQuotaError):
        check_note_quota(None, MAX_NOTES_PER_REPO_FILE, is_admin=False)


# -- האינדקס המקביל --

def test_repo_title_index_is_partial_on_repo_path():
    """הפילטר דורש ``repo_path`` קיים — כמו שאח שלו דורש ``board_id``.

    בלי זה, פתקי קובץ/לוח (שאין להם ``repo_path``) היו נכנסים לאינדקס עם
    ערך חסר, חולקים מפתח, ושני פתקים שונים עם אותו שם היו נדחים ב-E11000.
    """
    pfe = ONE_TITLE_PER_REPO_FILE_INDEX["partialFilterExpression"]
    assert pfe == {
        "title": {"$exists": True},
        "repo_name": {"$exists": True},
        "repo_path": {"$exists": True},
    }
    assert ONE_TITLE_PER_REPO_FILE_INDEX["unique"] is True
    assert [f for f, _ in ONE_TITLE_PER_REPO_FILE_INDEX["keys"]] == [
        "user_id",
        "repo_name",
        "repo_path",
        "title",
    ]
    assert ONE_TITLE_PER_REPO_FILE_INDEX["name"].endswith("_v1")


# ---------- חיפוש לפי שם ----------

@pytest.mark.parametrize("needle", [".*", "a(b", "^x$", "a|b", "config.py"])
def test_title_search_filter_escapes_regex_metacharacters(needle):
    """**ה-escaping הוא חלק מהחוזה.**

    בלעדיו ``.*`` תופס כל פתק בעל שם, ``a(b`` מפיל את מונגו בשגיאת פרסור,
    ו-``config.py`` תופס גם ``configXpy``.

    נופל אם ``re.escape`` יוסר.
    """
    import re

    flt = title_search_filter(7, needle)
    assert flt["title"]["$regex"] == re.escape(needle)
    # ולא נשארו מטא-תווים פעילים
    assert re.compile(flt["title"]["$regex"]).match(needle)


def test_title_search_filter_is_user_scoped_and_case_insensitive():
    """הסקופ הוא מה שחוסם את הסריקה לפתקי המשתמש בלבד.

    נופל אם ``int()`` יוסר (מזהה כמחרוזת לא תופס דבר) או אם דגל ``i`` ייעלם.
    """
    flt = title_search_filter("7", "x")
    assert flt["user_id"] == 7 and isinstance(flt["user_id"], int)
    assert flt["title"]["$options"] == "i"


def test_title_search_filter_declares_that_a_nameless_note_is_not_a_candidate():
    """``$exists`` מצהיר על הכוונה — פתק בלי שם אינו מועמד."""
    assert title_search_filter(7, "x")["title"]["$exists"] is True


# ---------- הארכיון בחיפוש ----------

def test_the_search_leaves_the_archive_out_by_the_same_definition_as_the_user_cap():
    """בלי ``include_archived`` הפילטר נושא את התנאי של :func:`active_notes_filter` — **אותו**
    תנאי, ולא עותק שנכתב שוב. שני הענפים, שם ותוכן, מקבלים אותו, כי הוא יושב לצד ה-``$or``.

    נופל אם ההסתרה תוסר, או תיכתב בצורה אחרת (``$exists: False``, ``$ne``)."""
    from sticky_notes_target import active_notes_filter, note_search_filter

    for flt in (note_search_filter(7, "x"), note_search_filter(7, "x", search_content=True)):
        assert {k: flt[k] for k in active_notes_filter(7)} == active_notes_filter(7), flt


def test_include_archived_brings_the_archive_back_and_only_true_does():
    """``True`` — בלי תנאי על ``archived_at``. כל ערך אחר, גם אמת לפי ``bool`` (``"false"``, ``1``),
    משאיר את ההסתרה: ``"false"`` שהגיע מבחוץ היה חושף את הארכיון דווקא כשביקשו שלא."""
    from sticky_notes_target import note_search_filter

    assert "archived_at" not in note_search_filter(7, "x", include_archived=True)
    for value in ("false", "true", 1, "1", None, False):
        assert note_search_filter(7, "x", include_archived=value)["archived_at"] is None, value


# ---------- פתקים שנמצאו בתגובות בשרשורים ----------

_NOTE_A = "6a8cfe7e35f97a799c443650"
_NOTE_B = "6a8cfe7e35f97a799c443651"


def test_comment_matches_are_a_third_branch_next_to_the_title_and_the_body():
    """המזהים ש-``note_threads.search_comments`` מצא נכנסים כענף ב-``$or`` — **לא** כתנאי מעל
    המחטים: פתק שנמצא בתגובה אינו צריך שהמילה תהיה בשם או בגוף. כמה תגובות באותו פתק הן מזהה
    אחד. נופל אם הענף ייכתב כתנאי נוסף (אז פתק שנמצא רק בתגובה לא יימצא בכלל)."""
    from bson import ObjectId

    from sticky_notes_target import note_search_filter

    flt = note_search_filter(7, "x", search_content=True, comment_note_ids=[_NOTE_B, _NOTE_A, _NOTE_A])

    assert flt["$or"][-1] == {"_id": {"$in": [ObjectId(_NOTE_A), ObjectId(_NOTE_B)]}}
    assert [list(branch) for branch in flt["$or"][:-1]] == [["title"], ["content"]]
    assert "_id" not in flt


def test_the_colour_the_archive_and_the_user_still_bind_a_note_found_in_a_comment():
    """הצבע, הסתרת הארכיון ו-``user_id`` יושבים **לצד** ה-``$or`` ולא בתוך ענף — ולכן הם חלים גם
    על פתק שנמצא דרך תגובה: פתק בצבע אחר, או בארכיון כשלא ביקשו, אינו נמצא, ואינו תופס מקום
    בתקרה. נופל אם הענף של המזהים יעקוף אותם."""
    from sticky_notes_target import active_notes_filter, note_color_query, note_search_filter

    flt = note_search_filter(7, "x", search_content=True, color_id="blue_light", comment_note_ids=[_NOTE_A])

    assert {k: flt[k] for k in active_notes_filter(7)} == active_notes_filter(7)
    assert flt["color"] == note_color_query("blue_light")["color"]
    assert all("color" not in branch and "user_id" not in branch for branch in flt["$or"])


@pytest.mark.parametrize("empty", [None, [], ()])
def test_no_comment_match_leaves_the_query_exactly_as_it_was(empty):
    """כשאף תגובה לא תאמה, השאילתה **זהה** לשאילתה שלפני הענף — אותה צורה, ואותה רשומה במטמון
    התוכניות של מונגו. נופל אם רשימה ריקה תהפוך ל-``{"_id": {"$in": []}}``."""
    from sticky_notes_target import note_search_filter

    before = note_search_filter(7, "x", search_content=True)
    assert note_search_filter(7, "x", search_content=True, comment_note_ids=empty) == before


def test_comment_matches_go_with_the_body_and_not_with_a_title_only_search():
    """הכרעת המשתמש: ב-MCP התגובות הולכות יחד עם הגוף, וחיפוש לפי שם בלבד אינו נוגע בהן. מזהים
    בלי ``search_content`` הם שגיאת קורא — לא ענף שמרחיב בשקט חיפוש שהתבקש לפי שם."""
    from sticky_notes_target import note_search_filter

    with pytest.raises(ValueError):
        note_search_filter(7, "x", comment_note_ids=[_NOTE_A])


# ---------- זהות היעד לצורך ניווט ----------

def test_note_target_ref_names_each_of_the_three_targets():
    assert note_target_ref({"file_id": "f1", "file_name": "a.md"}) == {
        "target": "file", "file_name": "a.md", "file_id": "f1",
    }
    assert note_target_ref({"board_id": "b1"}) == {"target": "board", "board_id": "b1"}
    assert note_target_ref({"repo_name": "CodeBot", "repo_path": "a.py"}) == {
        "target": "repo", "repo_name": "CodeBot", "repo_path": "a.py",
    }


def test_note_target_ref_never_leaks_scope_id():
    """``scope_id`` הוא hash פנימי של שם קובץ, לא מזהה ניווט.

    ``TARGET_FIELDS["file"]`` כולל אותו, ולכן שימוש חוזר בטבלה ההיא היה
    מדליף אותו ללקוח ככה כאילו אפשר לנווט לפיו.

    נופל אם מישהו יחליף את ``NOTE_TARGET_REF_FIELDS`` ב-``TARGET_FIELDS``.
    """
    ref = note_target_ref({"file_id": "f1", "file_name": "a.md", "scope_id": "user:1:file:deadbeef"})

    assert "scope_id" not in ref
    assert "scope_id" not in NOTE_TARGET_REF_FIELDS["file"]


def test_note_target_ref_does_not_raise_on_a_targetless_legacy_doc():
    """מסמך שנוצר לפני הבנאי עלול לא לשאת יעד כלל.

    שורה פגומה אחת אינה אמורה להרוג תוצאת חיפוש שלמה.

    נופל אם השומר על ``NoteTargetError`` יוסר.
    """
    assert note_target_ref({}) == {"target": "unknown"}
    assert note_target_ref({"content": "בלי יעד"}) == {"target": "unknown"}


def test_note_target_ref_rejects_half_a_repo_target():
    """חצי יעד אינו יעד — ולא ממציאים לו ``repo``."""
    assert note_target_ref({"repo_name": "CodeBot"}) == {"target": "unknown"}
    assert note_target_ref({"repo_path": "a.py"}) == {"target": "unknown"}


# ---------- ההלפרים מול המניפסט ----------

class _FakeDB:
    """ידית מסד מזויפת — בדיוק התפר שהוובאפ כבר מזריק בו כשל."""

    def __init__(self, names=None, files=None, raises=False):
        self._names = names
        self._files = files or []
        self._raises = raises
        self.last_query = None

    class _Coll:
        def __init__(self, outer, kind):
            self._outer, self._kind = outer, kind

        def distinct(self, field):
            if self._outer._raises:
                raise RuntimeError("db down")
            return self._outer._names

        def find_one(self, query, projection=None):
            self._outer.last_query = query
            if self._outer._raises:
                raise RuntimeError("db down")
            for doc in self._outer._files:
                if all(doc.get(k) == v for k, v in query.items()):
                    return {"_id": 1}
            return None

    @property
    def repo_metadata(self):
        return self._Coll(self, "meta")

    @property
    def repo_files(self):
        return self._Coll(self, "files")


def test_mirrored_repo_names_distinguishes_failure_from_empty():
    """``None`` אינו "אין ריפואים".

    אם כשל יקרוס ל-``set()``, יצירת פתק תחזיר ``repo_not_found`` במקום
    להיסגר — כלומר תדווח על מצב עולם שלא נבדק.

    נופל אם ה-``except`` יחזיר ``set()``.
    """
    assert mirrored_repo_names(_FakeDB(raises=True)) is None
    assert mirrored_repo_names(_FakeDB(names=[])) == set()
    assert mirrored_repo_names(_FakeDB(names=["CodeBot", "Other", None])) == {"CodeBot", "Other"}


def test_mirrored_repo_names_rejects_a_non_list_answer():
    """דרייבר שמחזיר משהו אחר אינו "אין ריפואים" אלא לא-ידוע."""
    assert mirrored_repo_names(_FakeDB(names="CodeBot")) is None


def test_repo_file_exists_is_tri_state():
    """כשל שאילתה אינו "הקובץ נעלם".

    אם ה-``except`` יחזיר ``False``, תקלת מסד חולפת תסמן כל קובץ חי כמיותם
    ותחסום כל יצירה עם הקוד הלא נכון.

    נופל אם התלת-מצביות תיהרס.
    """
    db = _FakeDB(files=[{"repo_name": "CodeBot", "path": "a.py"}])
    assert repo_file_exists(db, "CodeBot", "a.py") is True
    assert repo_file_exists(db, "CodeBot", "gone.py") is False
    assert repo_file_exists(_FakeDB(raises=True), "CodeBot", "a.py") is None


def test_repo_file_exists_queries_the_manifest_field_name():
    """**השדה הוא ``path``, לא ``repo_path``** — כך האינדוקסר כותב אותו.

    מי ש"יסדר" את זה לשם אחיד יגרום לכל קובץ להיראות מיותם ולכל יצירת
    פתק להיחסם, בלי שום שגיאה.

    נופל אם שם השדה בשאילתה ישתנה.
    """
    db = _FakeDB(files=[{"repo_name": "CodeBot", "path": "a.py"}])
    repo_file_exists(db, "CodeBot", "a.py")

    assert db.last_query == {"repo_name": "CodeBot", "path": "a.py"}


# ---------------------------------------------------------------------------
# צבע הפתק — הפלטה, הקיפול, והקלט שמגיע מחוץ לתהליך
# ---------------------------------------------------------------------------


def test_the_palette_matches_the_colours_that_were_specified():
    """הפלטה **סגורה**, והגוונים הם מה שנבחר — לא מה שהתגלגל.

    זו הבדיקה שנופלת כשמישהו משנה גוון בלי לשים לב, או מוסיף צבע נוסף
    בלי להחליט עליו. היא בכוונה מוקלדת ולא נגזרת מהמודול: בדיקה שקוראת
    את אותו מקור שהיא בודקת אינה בודקת כלום.

    ``yellow`` הוא הצהוב שפתקים נולדו בו תמיד, והוא צבע בפלטה ככל צבע
    אחר — לא גוון היסטורי של ``yellow_light``. הם קרובים, והם נפרדים.
    """
    from sticky_notes_target import NOTE_COLORS, NOTE_COLOR_ORDER

    assert NOTE_COLOR_ORDER == (
        "yellow", "yellow_light", "ivory", "green_light", "orange_light",
        "blue_light", "purple_light", "pink_light",
    )
    assert {cid: spec["hex"] for cid, spec in NOTE_COLORS.items()} == {
        "yellow": "#ffffcc",
        "yellow_light": "#ffffba",
        "ivory": "#fffff0",
        "green_light": "#dbffe3",
        "orange_light": "#ffeddb",
        "blue_light": "#f0f8ff",
        "purple_light": "#f5ecfe",
        "pink_light": "#ffdbdf",
    }
    # כל צבע נושא תווית עברית — היא מה שהמשתמש קורא בבורר, ושם ריק שם
    # הוא עיגול בלי הסבר.
    for cid, spec in NOTE_COLORS.items():
        assert spec["label"].strip(), cid


def test_hex_of_the_palette_folds_into_its_id_in_every_spelling():
    """**אותו צבע, צורה אחת במסד.** זו כל מטרת המזהה.

    ארבע צורות כתיבה של אותו ורוד בדיוק חייבות להגיע לאותו ערך מאוחסן;
    אחרת סינון לפי צבע מחזיר חלק מהפתקים, בלי שגיאה ובלי סימן.

    נופל אם הקיפול לפלטה או הנורמליזציה יבוטלו.
    """
    from sticky_notes_target import resolve_note_color

    for spelling in ("#FFDBDF", "#ffdbdf", "#ffdbdfff", "pink_light", "  PINK_LIGHT  "):
        assert resolve_note_color(spelling) == "pink_light", spelling


def test_an_existing_note_enters_the_palette_without_changing_shade():
    """**זו כל ההחלטה: פתק קיים נכנס לפלטה ולא זז.**

    ``#FFFFCC`` הוא ברירת המחדל שפתקים נולדו בה תמיד, ולכן כמעט כל פתק
    שקיים היום נושא אותו. הוא צבע בפלטה בזכות עצמו — ומכאן ששלושת
    הדברים קורים יחד: הוא מזוהה (הבורר מסמן אותו, וסינון לפי צבע מוצא
    אותו), הוא נשמר כמזהה, ו**הגוון שמוצג נשאר בדיוק מה שהיה**.

    נופל אם ``yellow`` יוסר מהפלטה, או אם ``#FFFFCC`` יתחיל להתמפות
    ל-``yellow_light`` — ואז כל פתק קיים בעולם היה משנה גוון בלי שאיש
    ביקש.
    """
    from sticky_notes_target import note_color_hex, note_color_id, resolve_note_color

    assert resolve_note_color("#FFFFCC") == "yellow"
    assert resolve_note_color("#ffc") == "yellow", "קיצור ``#rgb`` מתפרש כמו בדפדפן"
    assert note_color_id("#FFFFCC") == "yellow"
    assert note_color_hex("#FFFFCC") == "#ffffcc", "הגוון לא זז"

    # ושני הצהובים נשארים נפרדים — קרובים, אבל לא אותו צבע.
    assert resolve_note_color("#ffffba") == "yellow_light"
    assert note_color_hex("yellow") != note_color_hex("yellow_light")


def test_a_colour_outside_the_palette_survives_as_legacy():
    """‏``hex`` שאינו בפלטה **אינו נמחק ואינו מוחלף בכוח** — רק מנורמל.

    הוא ממשיך להיראות בדיוק כפי שנראה, ו-``note_color_id`` מחזיר ``""``
    עליו — שאינו כשל אלא התשובה הנכונה ל"הצבע הזה אינו בפלטה".

    נופל אם צבע legacy יידרס בברירת המחדל.
    """
    from sticky_notes_target import note_color_hex, note_color_id, resolve_note_color

    assert resolve_note_color("#AABBCC") == "#aabbcc"
    assert note_color_hex("#AABBCC") == "#aabbcc", "ממשיך להיראות אותו דבר"
    assert note_color_id("#AABBCC") == ""

    # חמש ושבע ספרות אינן צורת CSS חוקית, אבל הרג'קס שקדם לפלטה קיבל
    # אותן — ולכן הן נשארות ``legacy`` ולא נדחות לאחור.
    assert resolve_note_color("#12345") == "#12345"


@pytest.mark.parametrize("value", [None, 5, 3.5, ["#ffffba"], {"hex": "#ffffba"}, True, b"#ffffba"])
def test_a_colour_that_arrived_from_outside_the_process_never_reaches_strip(value):
    """גוף JSON יכול לשאת כל טיפוס, ו-``.strip()`` על רובם **זורק**.

    התוצאה של זריקה כאן היא 500 במקום 400 — קריסה לפני שהוולידציה
    הספיקה לומר מה לא תקין. שלוש הפונקציות חייבות להחזיר ערך שפוי לכל
    טיפוס, ולא רק למחרוזת.

    נופל אם בדיקת הטיפוס תוסר מאחת מהן.
    """
    from sticky_notes_target import (
        DEFAULT_NOTE_COLOR_ID, NOTE_COLORS,
        normalize_color_hex, note_color_hex, note_color_id, resolve_note_color,
    )

    assert resolve_note_color(value) == DEFAULT_NOTE_COLOR_ID
    assert resolve_note_color(value, default=None) == ""
    assert note_color_id(value) == ""
    assert note_color_hex(value) == NOTE_COLORS[DEFAULT_NOTE_COLOR_ID]["hex"]
    assert normalize_color_hex(value) == ""


def test_create_falls_back_but_update_drops():
    """שתי התנהגויות שונות לאותו ערך פסול, וההבדל הוא כוונת הקורא.

    ביצירה אין צבע קודם, ולכן ברירת מחדל היא התשובה. בעדכון **יש** צבע
    קודם שהמשתמש בחר, וכתיבת ברירת מחדל עליו הייתה מוחקת בחירה שאיש לא
    ביקש לשנות.

    נופל אם ``default=None`` יפסיק להבדיל.
    """
    from sticky_notes_target import DEFAULT_NOTE_COLOR_ID, resolve_note_color

    assert resolve_note_color("שטויות") == DEFAULT_NOTE_COLOR_ID == "yellow"
    assert resolve_note_color("שטויות", default=None) == ""


def test_the_displayed_hex_is_derived_and_never_stored_beside_the_id():
    """**מקור אחד.** שינוי גוון בטבלה משנה את מה שמוצג, בלי לגעת באף פתק.

    זו ההבטחה שבגללה נשמר מזהה ולא ``hex``, והבדיקה מוכיחה אותה במקום
    להצהיר עליה: מזייפים גוון חדש בטבלה, ופתק ששמור כ-``yellow_light``
    מקבל אותו מיד.

    נופל אם ה-``hex`` ייכתב לצד המזהה במקום להיגזר ממנו.
    """
    import sticky_notes_target as target

    original = target.NOTE_COLORS["pink_light"]["hex"]
    try:
        target.NOTE_COLORS["pink_light"]["hex"] = "#abcdef"
        assert target.note_color_hex("pink_light") == "#abcdef"
    finally:
        target.NOTE_COLORS["pink_light"]["hex"] = original
    assert target.note_color_hex("pink_light") == original
