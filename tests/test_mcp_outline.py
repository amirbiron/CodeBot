"""מפת סימבולים ב-``codekeeper_get_repo_file``.

הרקע: ``webapp/app.py`` הוא 20,035 שורות. בלי מפה, סוכן שמחפש בו פונקציה
קורא טווח ומנחש. עם מפה הוא מקבל שורת התחלה וסיום ועובר ל-``lines=``.
"""

from __future__ import annotations

import ast
import io
import pathlib
import re
import subprocess
import sys
import time
import tokenize
from collections import Counter

import pytest

from mcp_server import answer_size, repo_handlers
from mcp_server.outline import extract_outline
from mcp_server.outline_scanners import _ceiling

# ---------------------------------------------------------------------------
# כלל מרחב השמות
#
# מרחב שמות בפייתון הוא פונקציה או מחלקה. ``if``/``try``/``with`` אינם.
# הכלל הזה החליף שלושה מקרים פרטיים — מתודות, פונקציות מקוננות, ומחלקות
# fallback בתוך ``except ImportError`` — והוא מה שהופך את המפה לשלמה.
# ---------------------------------------------------------------------------


def _names(text, **kw):
    return [row["name"] for row in extract_outline(text, "x.py", **kw)["symbols"]]


def _names_of(result):
    """השמות מתוך תשובה של ``extract_outline`` שכבר נקראה על נתיב אחר."""
    return [row["name"] for row in result["symbols"]]


def test_a_nested_function_is_prefixed_by_the_function_that_holds_it():
    """``build_mcp`` ב-``mcp_server/server.py`` מכילה 24 כלים מקוננים.

    בלי ירידה לעומק, אאוטליין של הקובץ הזה החזיר 9 סימבולים במקום 38,
    ו-``build_mcp`` נראתה כבלוק אטום של 513 שורות. סוכן שביקש מפה כדי
    למצוא כלי לערוך — קיבל מפה שהכלי לא נמצא בה.
    """
    assert _names("def outer():\n    def inner():\n        pass\n") == [
        "outer",
        "outer.inner",
    ]


def test_a_method_is_the_same_rule_at_depth_two():
    assert _names("class C:\n    def m(self):\n        pass\n") == ["C", "C.m"]


def test_a_control_block_is_not_a_namespace_and_adds_no_prefix():
    """זה הפער השני, ונמצא רק אחרי שהראשון תוקן.

    רקורסיה שיורדת רק לתוך גופי פונקציות ומחלקות עדיין החמיצה 62
    סימבולים ב-``webapp/app.py``, כי ``_Missing``, ``_NoCache`` ו-
    ``_NativeThread`` מוגדרות בתוך ``except ImportError`` — דפוס
    ה-fallback הרגיל. ``try`` אינו מרחב שמות, ולכן אין תחילית.
    """
    text = (
        "try:\n"
        "    from x import Thing\n"
        "except ImportError:\n"
        "    class Thing:\n"
        "        def method(self):\n"
        "            pass\n"
    )

    assert _names(text) == ["Thing", "Thing.method"]


@pytest.mark.parametrize(
    "block", ["if True:", "with open('f') as f:", "for i in []:", "while True:"]
)
def test_no_control_block_introduces_a_namespace(block):
    assert _names(f"{block}\n    def f():\n        pass\n") == ["f"]


def test_an_async_function_is_a_symbol_like_any_other():
    assert _names("async def f():\n    async def g():\n        pass\n") == [
        "f",
        "f.g",
    ]


# ---------------------------------------------------------------------------
# המונה הבלתי תלוי
#
# ``ast.walk`` הוא אותה ספרייה שהמימוש משתמש בה, ולכן השוואה מולו קרובה
# מדי להשוואת פונקציה לעצמה. ``tokenize`` הוא **לקסר**: הוא לא בונה עץ,
# הוא סופר אסימונים בזרם התווים. זה מונה שנגזר ממקור אחר לגמרי.
# ---------------------------------------------------------------------------


def _count_definitions_by_tokenize(text: str) -> int:
    return sum(
        1
        for token in tokenize.generate_tokens(io.StringIO(text).readline)
        if token.type == tokenize.NAME and token.string in ("def", "class")
    )


#: **הנתיבים נגזרים מהקובץ הזה ולא מספריית העבודה.** כשהם היו יחסיים,
#: הרצה מספרייה אחרת לא נכשלה — היא **דילגה**: נמדד, 124 עוברים ו-17
#: מדולגים במקום 141, והחבילה דיווחה ירוק. בין המדולגים היו שלושת המונים
#: שרצים על כל התבניות, כלומר כל ההגנה על הבאגים שתוקנו כאן נעלמה בשקט.
#: זו המוסכמה שכבר קיימת בריפו, ראו ``tests/test_dashboard_admin_repos.py``.
_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

_REAL_FILES = [
    "mcp_server/server.py",
    "mcp_server/repo_backend.py",
    "database/manager.py",
    "webapp/app.py",
    "main.py",
]


@pytest.mark.parametrize("relative", _REAL_FILES)
def test_the_outline_finds_every_definition_in_a_real_file(relative):
    """הבדיקה שהייתה תופסת את שני הפערים מלכתחילה.

    היא רצה על קבצי הריפו עצמם ולא על דוגמאות, כי שני הפערים התגלו
    דווקא במבנים שקיימים כאן ולא במבנים שחשבתי עליהם.
    """
    path = _REPO_ROOT / relative
    if not path.exists():  # pragma: no cover - הריפו תמיד מכיל אותם
        pytest.skip(f"{relative} לא קיים")
    text = path.read_text(encoding="utf-8")

    found = extract_outline(text, relative)

    assert found["total"] == _count_definitions_by_tokenize(text), relative


def test_the_independent_counter_can_actually_fail():
    """מונה שלא מסוגל להפיל מימוש שגוי אינו ראיה.

    הגרסה שירדה רק לתוך גופי פונקציות מוצגת כאן במפורש, ו-``tokenize``
    סופר יותר ממה שהיא מוצאת.
    """
    text = (
        "try:\n"
        "    class Stub:\n"
        "        def m(self):\n"
        "            pass\n"
        "except ImportError:\n"
        "    Stub = None\n"
    )

    shallow = [n for n in ast.parse(text).body if isinstance(n, ast.ClassDef)]

    assert shallow == []  # ``class`` יושבת בתוך ``try``, לא ב-``body``
    assert _count_definitions_by_tokenize(text) == 2
    assert extract_outline(text, "x.py")["total"] == 2


# ---------------------------------------------------------------------------
# מעטרים
# ---------------------------------------------------------------------------


def test_the_range_starts_at_the_decorator_and_not_at_the_def():
    """ב-``webapp/app.py`` 203 מתוך 408 הפונקציות ברמה העליונה מעוטרות.

    ``node.lineno`` מצביע על ה-``def``, ולכן טווח שנקרא לפי האאוטליין היה
    מתחיל שורה אחרי ``@app.route(...)`` — כלומר מחמיץ בדיוק את מה שמזהה
    את הנתיב.
    """
    text = "@app.route('/x')\n@wraps(f)\ndef view():\n    pass\n"

    symbols = extract_outline(text, "x.py")["symbols"]

    assert symbols[0]["start"] == 1
    assert symbols[0]["end"] == 4


# ---------------------------------------------------------------------------
# שמות אינם ייחודיים
# ---------------------------------------------------------------------------


def test_two_symbols_may_share_a_full_name_and_both_survive():
    """נגזרת ישירה של כלל מרחב השמות: ``if``/``else`` אינם מרחב.

    זה לא תרחיש מומצא — ב-``webapp/app.py`` וב-``main.py`` יש היום שישה
    מקרים כאלה, למשל ``login_required.decorated_function`` בשורות 3448
    ו-3465. כל שלב שיחזיק את הסימבולים ב-dict לפי שם ימחק אחד מהם בשקט.
    """
    text = (
        "import sys\n"
        "if sys.version_info >= (3, 11):\n"
        "    def parse():\n"
        "        pass\n"
        "else:\n"
        "    def parse():\n"
        "        pass\n"
    )

    symbols = extract_outline(text, "x.py")["symbols"]

    assert [row["name"] for row in symbols] == ["parse", "parse"]
    assert [row["start"] for row in symbols] == [3, 6]


def test_real_duplicate_names_in_the_repo_are_not_collapsed():
    """כל שם כפול מוחזר במספר המופעים המלא שלו.

    הטסט נגזר מהסימבולים עצמם ולא ננעל על שם ספציפי: ``app.py`` משתנה,
    והתכונה שנבדקת היא שאף שלב לא ממפתח לפי שם — לא איזה שם במקרה כפול.
    """
    path = _REPO_ROOT / "webapp" / "app.py"
    if not path.exists():  # pragma: no cover
        pytest.skip("webapp/app.py לא קיים")

    text = path.read_text(encoding="utf-8")
    symbols = extract_outline(text, "webapp/app.py")["symbols"]

    # העוגן הבלתי תלוי. הגרסה הקודמת של הטסט הזה גזרה גם את הציפייה וגם
    # את הבדיקה מאותה רשימה, ולכן ``len(rows) == occurrences`` היה
    # טאוטולוגיה: קריסה **חלקית** — שם כפול אחד שנעלם ואחר שנשאר — הייתה
    # עוברת. הספירה מול ה-לקסר היא מה שתופס כל קריסה, מלאה או חלקית.
    assert len(symbols) == _count_definitions_by_tokenize(text)

    repeated = {name: n for name, n in Counter(r["name"] for r in symbols).items() if n > 1}

    assert repeated, "אין שמות כפולים — הטסט מאבד את מה שהוא בודק"
    for name in repeated:
        starts = {row["start"] for row in symbols if row["name"] == name}
        assert len(starts) == repeated[name]


# ---------------------------------------------------------------------------
# הסדר, ומה שהעימוד נשען עליו
# ---------------------------------------------------------------------------


def test_symbols_are_ordered_by_start_line():
    text = "def b():\n    pass\n\n\ndef a():\n    pass\n"

    starts = [row["start"] for row in extract_outline(text, "x.py")["symbols"]]

    assert starts == sorted(starts)


def test_the_order_is_stable_across_calls():
    """עימוד בלי סדר יציב הוא באג ממתין: סימבול יכול לדלג בין עמודים."""
    path = _REPO_ROOT / "webapp" / "app.py"
    if not path.exists():  # pragma: no cover
        pytest.skip("webapp/app.py לא קיים")
    text = path.read_text(encoding="utf-8")

    first = extract_outline(text, "webapp/app.py")["symbols"]
    second = extract_outline(text, "webapp/app.py")["symbols"]

    assert first == second


# ---------------------------------------------------------------------------
# ``symbol=`` — החוזה
# ---------------------------------------------------------------------------


def test_the_filter_matches_the_full_name_so_a_namespace_returns_its_children():
    """``symbol="C"`` מחזיר גם את המחלקה וגם את מה שבתוכה.

    זו התנהגות מכוונת — "תן לי הכול תחת המרחב הזה" — ולכן היא מקובעת
    ולא נשארת תופעת לוואי של התאמת תת-מחרוזת.
    """
    text = "class Outer:\n    def inner(self):\n        pass\n\n\ndef other():\n    pass\n"

    assert _names(text, symbol="Outer") == ["Outer", "Outer.inner"]


def test_the_filter_is_case_insensitive():
    assert _names("def ApiHandler():\n    pass\n", symbol="apihandler") == ["ApiHandler"]


def test_total_counts_matches_and_not_the_whole_file():
    """העימוד נשען על ``total``. אם הוא סופר את הקובץ ולא את ההתאמות,
    הקורא יבקש עמוד שני שלא קיים."""
    text = "def alpha():\n    pass\n\n\ndef beta():\n    pass\n\n\ndef gamma():\n    pass\n"

    assert extract_outline(text, "x.py")["total"] == 3
    assert extract_outline(text, "x.py", symbol="alpha")["total"] == 1


# ---------------------------------------------------------------------------
# ערוץ הכשל
# ---------------------------------------------------------------------------


def test_a_file_with_no_scanner_says_so_instead_of_returning_nothing():
    """**הסיומת כאן הייתה ``.rst``, והטסט התיישן ברגע שנוספה לו תמיכה.**

    שם הטסט גם אמר "non_python" אחרי שנוספו שלוש שפות. הסיומת נגזרת עכשיו
    **מתוך** מה שהראוטר אינו מכיר, כדי שהיא לא תוכל להתיישן שוב בשקט.
    """
    from mcp_server.outline import _SCANNERS

    assert ".md" not in _SCANNERS, "בחר סיומת אחרת שהראוטר אינו מכיר"

    assert extract_outline("# Title\n", "docs/page.md") == {
        "status": "no_outline",
        "reason": "unsupported_language",
    }


@pytest.mark.parametrize(
    "text",
    [
        "def f(:\n    pass\n",       # תחביר שבור
        "print 'hello'\n",           # פייתון 2
        "def f():\n    x = '\ud800'\n",  # surrogate — UnicodeEncodeError, לא SyntaxError
    ],
)
def test_unparsable_input_is_reported_and_never_raised(text):
    """``except SyntaxError`` לבדו היה מפיל את הכלי על השלישי.

    סוג החריגה תלוי-גרסה: בייט אפס הוא ``SyntaxError`` ב-3.11
    ו-``ValueError`` במקומות אחרים. מניית סוגים היא הגישה השברירית, ולכן
    ההרחבה גורפת — אבל **רק** סביב הפרסינג.
    """
    result = extract_outline(text, "x.py")

    assert result["status"] == "no_outline"
    assert result["reason"] == "parse_error"
    assert result["error_type"]


def test_the_reason_names_the_exception_class():
    """``except`` רחב בלי שם המחלקה הורג את היכולת לאבחן."""
    result = extract_outline("def f():\n    x = '\ud800'\n", "x.py")

    assert result["error_type"] == "UnicodeEncodeError"


def test_a_bug_in_the_traversal_is_not_swallowed_as_no_outline(monkeypatch):
    """ההרחבה עוטפת את הפרסינג בלבד, ובכוונה.

    אילו היא עטפה את כל הפונקציה, ``AttributeError`` על צומת לא צפוי היה
    חוזר כ-``no_outline`` וקובץ תקין היה נראה כאילו אין לו סימבולים —
    בדיוק הכישלון השקט של K11, שכבה אחת פנימה.

    ``_collect`` עברה ל-``outline_scanners.python`` כשהחילוץ פוצל לסורק
    לכל שפה. **הטענה לא השתנתה** — רק כתובת המטרה של ה-monkeypatch.
    """
    import mcp_server.outline as module
    import mcp_server.outline_scanners.python as scanner

    def _explode(_tree, _lines):
        raise AttributeError("boom")

    monkeypatch.setattr(scanner, "_collect", _explode)

    with pytest.raises(AttributeError):
        module.extract_outline("def f():\n    pass\n", "x.py")


def test_a_file_the_router_does_not_recognise_never_reaches_a_scanner(monkeypatch):
    """הראוטר מכריע לפי הסיומת, ולא מנסה לפרוס ונופל.

    זו ההבחנה שקל לאבד: מימוש שקורא לסורק הפייתון תמיד ומסתמך על
    ``SyntaxError`` כדי להחזיר ``unsupported_language`` נראה עובד — עד
    שקובץ **כן** נפרס במקרה כפייתון תקין. כותרת Markdown היא הדוגמה
    הנקייה: ``# Title`` הוא הערה חוקית בפייתון, ולכן מפה ריקה הייתה
    חוזרת עם ``status: ok`` במקום הצהרה שהשפה לא נתמכת.

    **הדוגמה כאן הייתה ``.css`` עד שהוא נעשה נתמך**, וזה עצמו הלקח:
    סיומת שנבחרה כ"לא נתמכת" היום עשויה להיות נתמכת מחר, ולכן הטסט
    בודק את התכונה ולא את השפה. הסורק מוחלף במלכודת שזורקת: אם הראוטר
    נגע בו, הטסט נופל בקול במקום להחזיר את התשובה הנכונה במקרה.
    """
    import mcp_server.outline as module
    import mcp_server.outline_scanners.python as scanner

    def _trap(_text):
        raise AssertionError("סורק הפייתון נקרא על קובץ שאינו פייתון")

    monkeypatch.setattr(scanner, "extract", _trap)
    monkeypatch.setitem(module._SCANNERS, ".py", _trap)

    assert module.extract_outline("# Title\n", "README.md") == {
        "status": "no_outline",
        "reason": "unsupported_language",
    }

    # ואותה מלכודת **כן** נתפסת על ``.py``, אחרת הטסט היה עובר גם על
    # ראוטר שלא קורא לאף סורק לעולם.
    with pytest.raises(AssertionError):
        module.extract_outline("x{}", "mod.py")


def test_the_router_sorts_what_a_scanner_hands_it_back_unsorted():
    """המיון הוא חוזה חוצה-מודולים, ועד עכשיו לא היה לו טסט.

    ``_collect`` עובר על העץ עם מחסנית LIFO, ולכן מה שהוא מחזיר **אינו**
    ממוין: סימבול מקונן חוזר אחרי אח שמופיע אחריו בקובץ. על
    ``webapp/app.py`` זה 523 מתוך 526 סימבולים מחוץ למקום, ועמוד ראשון
    שמכיל שמות אחרים לגמרי.

    הטסטים הקיימים לא יכלו לתפוס את זה: ``test_symbols_are_ordered_by_start_line``
    משתמש בשתי הגדרות ברמה העליונה, שהסדר הגולמי שלהן כבר ממוין;
    ``test_the_order_is_stable_across_calls`` משווה שתי קריאות לפונקציה
    טהורה ודטרמיניסטית, ולכן עובר גם בלי מיון בכלל. נמדד: מחיקת שורת
    ``rows.sort`` משאירה את כל 64 הטסטים ירוקים.

    הקלט כאן הוא המינימלי שבו הסדר הגולמי שונה מהממוין: ``[1, 6, 2]``
    מול ``[1, 2, 6]``.
    """
    from mcp_server.outline_scanners.python import extract

    text = "def outer():\n    def inner():\n        pass\n\n\ndef top():\n    pass\n"

    # העוגן הבלתי תלוי: הסורק **באמת** מחזיר לא-ממוין. בלי הקביעה הזו
    # הטסט היה עלול לעבור על קלט שממילא מגיע ממוין, ואז הוא לא בודק כלום.
    raw = [row["start"] for row in extract(text)["symbols"]]
    assert raw != sorted(raw), "הקלט מגיע ממוין — הטסט מאבד את מה שהוא בודק"

    ordered = extract_outline(text, "x.py")["symbols"]

    assert [row["start"] for row in ordered] == [1, 2, 6]
    assert [row["name"] for row in ordered] == ["outer", "outer.inner", "top"]


def test_the_longest_matching_suffix_wins_and_not_the_first_registered():
    """הכלל קיים בשביל סיומת מורכבת שעוד לא נוספה, ולכן הוא לא מוגן מאליו.

    עם הטבלה של היום התוצאה זהה בכל סדר, כי ``.py`` אינו סיומת של
    ``.pyi``. כלומר מי ש"יפשט" את הלולאה חזרה לאיטרציה רגילה על המילון
    לא יראה שום טסט נופל — ואז ``.html.j2`` ינותב לסורק של ``.j2``
    בשקט. הטסט רושם שתי סיומות חופפות ומקבע את הכלל בזמן שהוא עוד זול.
    """
    import mcp_server.outline as module

    monkey = {".j2": lambda _t: {"symbols": [{"name": "generic", "start": 1, "end": 1}]},
              ".html.j2": lambda _t: {"symbols": [{"name": "specific", "start": 1, "end": 1}]}}

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(module, "_SCANNERS", monkey)

        assert _names_of(module.extract_outline("x", "page.html.j2")) == ["specific"]
        assert _names_of(module.extract_outline("x", "page.j2")) == ["generic"]


@pytest.mark.parametrize(
    "shape",
    [
        {"status": "error", "reason": "tree_sitter_missing"},  # status שאינו בחוזה
        {},                                                     # מילון בלי כלום
        {"symbols": None},                                      # המפתח קיים, הערך לא
        None,                                                   # לא מילון בכלל
        [],                                                     # ולא רצף
    ],
    ids=["other-status", "empty-dict", "symbols-is-none", "none", "list"],
)
def test_a_scanner_returning_a_shape_outside_the_contract_fails_loudly(shape):
    """סורק שבור נופל בקול ועם אבחון — לא ב-``KeyError`` סתום.

    הבדיקה הקודמת הייתה ``status == "no_outline"`` ואז ``result["symbols"]``,
    כלומר היא כיסתה בדיוק את שתי הצורות שהיו קיימות. צורה שלישית הפילה
    ``KeyError('symbols')`` או ``AttributeError`` — ו**שום שלב במסלול לא
    עוטף בחריגה**: לא ``_outline_response`` ולא ``RepoBackend.get_file``.
    כלומר החריגה הייתה בורחת דרך הכלי, בלי לומר מי הסורק ומה הוא החזיר.

    הבחירה היא ליפול, לא לבלוע: קלט פגום חוזר כערך, באג שלנו נופל. מה
    שהיה חסר הוא האבחון, ולכן נבדק גם שההודעה נוקבת בנתיב.
    """
    import mcp_server.outline as module

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(module._SCANNERS, ".py", lambda _t: shape)

        with pytest.raises(TypeError, match="mod.py"):
            module.extract_outline("x", "mod.py")


@pytest.mark.parametrize(
    ("label", "shape"),
    [
        ("no-end", {"symbols": [{"name": "f", "start": 1}]}),
        ("no-start", {"symbols": [{"name": "f", "end": 3}]}),
        ("no-name", {"symbols": [{"start": 1, "end": 3}]}),
        ("start-is-str", {"symbols": [{"name": "f", "start": "1", "end": 3}]}),
        ("end-is-none", {"symbols": [{"name": "f", "start": 1, "end": None}]}),
        ("row-is-not-a-dict", {"symbols": ["oops"]}),
        ("no-outline-without-reason", {"status": "no_outline"}),
    ],
)
def test_a_malformed_symbol_record_is_caught_before_it_reaches_the_client(label, shape):
    """הבדיקה על **תוכן** הרשימה, ולא רק על כך שהיא רשימה.

    הבדיקה החיצונית לבדה עצרה שלוש צורות ופספסה את הרביעית, שהיא
    החמורה מכולן: נמדד שרשומה **בלי** ``end`` עברה את כל המסלול והגיעה
    ללקוח כ-``{"ok": true, "status": "outline", "symbols": [{"name": "f",
    "start": 1}]}`` — תשובה שנראית שלמה לגמרי. ה-``sort`` נוגע רק ב-
    ``start`` וב-``name``, ולכן ``end`` לא נבדק בשום מקום לאורך המסלול,
    והוא בדיוק השדה שכל הפיצ'ר קיים בשבילו: ממנו נגזר ה-``lines=`` הבא.

    השאר נפלו ב-``KeyError`` או ב-``TypeError`` סתומים שלא אמרו איזו
    רשומה פגומה. עכשיו כולן עוברות באותו אבחון, עם המקום ברשימה.
    """
    import mcp_server.outline as module

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(module._SCANNERS, ".py", lambda _t, _v=shape: _v)

        with pytest.raises(TypeError, match="mod.py"):
            module.extract_outline("x", "mod.py")


def test_the_diagnostic_names_which_record_is_malformed_and_not_only_that_one_is():
    """אבחון שלא אומר איפה הבעיה הוא KeyError עם ניסוח יפה יותר.

    על קובץ אמיתי יש מאות רשומות. "משהו לא בסדר" בלי מיקום היה משאיר
    את הקורא לחפש ידנית, וזו בדיוק הסיבה שהמסלול הזה זורק ולא בולע.
    """
    import mcp_server.outline as module

    rows = [{"name": f"f{i}", "start": i, "end": i} for i in range(5)]
    rows[3] = {"name": "broken", "start": 3}  # חסר end

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(module._SCANNERS, ".py", lambda _t: {"symbols": rows})

        with pytest.raises(TypeError) as caught:
            module.extract_outline("x", "mod.py")

    assert "3" in str(caught.value)
    assert "broken" in str(caught.value)


def test_the_two_shapes_the_contract_does_allow_are_not_rejected():
    """הצד השני של אותו חוזה, ובטסט נפרד ובכוונה.

    ``{"status": "no_outline", ...}`` היא צורה **חוקית**, ולכן היא לא
    שייכת לרשימת הצורות הפסולות שלמעלה — טסט ששמו "נופל בקול" שמכיל
    מקרה שאינו אמור ליפול הוא טסט ששמו סותר את מה שהוא בודק. האכיפה
    שנוספה כאן אסור לה להדק יותר מדי ולדחות כשל לגיטימי של סורק.
    """
    import mcp_server.outline as module

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(
            module._SCANNERS, ".py",
            lambda _t: {"status": "no_outline", "reason": "parse_error", "line": 7},
        )

        assert module.extract_outline("x", "mod.py") == {
            "status": "no_outline",
            "reason": "parse_error",
            "line": 7,
        }

    with pytest.MonkeyPatch.context() as patch:
        # רשימה ריקה של סימבולים היא הצלחה, לא כשל: קובץ פייתון תקין
        # בלי אף הגדרה הוא מקרה אמיתי ונפוץ.
        patch.setitem(module._SCANNERS, ".py", lambda _t: {"symbols": []})

        assert module.extract_outline("x", "mod.py") == {
            "status": "ok",
            "symbols": [],
            "total": 0,
        }


def test_a_lone_carriage_return_is_refused_instead_of_raising_indexerror():
    """שתי הגדרות של "שורה" שנפרדות, וסירוב מפורש במקום מפה שקרית.

    ``ast.parse`` סופר עם universal newlines ולכן ``\\r`` בודד הוא אצלו
    שורה חדשה; ``apply_line_range`` מפצל ב-``split("\\n")``, וההערה שם
    מנמקת למה — ``file.lines_count`` נספר כך ומשותף עם הוובאפ.

    נמדד על הקלט הזה לפני התיקון: ``ast`` דיווח על ``def`` בשורה 5 בטקסט
    ש-``split("\\n")`` רואה כשורה **אחת**, ו-``_start_line`` נפל ב-
    ``IndexError`` שבורח דרך הכלי — אף שלב במסלול לא עוטף בחריגה.

    התיקון אינו רק להימנע מהנפילה: מפה שהייתה חוזרת עם שורה 5 מצביעה
    למקום ש-``lines=[5, 6]`` לא מגיע אליו, וזה הערך היחיד של המפה.
    """
    text = "x = 1\rx = 2\rx = 3\r@deco\rdef f():\r    pass\r"

    # העוגן הבלתי תלוי: השתיים באמת חלוקות על הקלט הזה. בלי הקביעה הזו
    # הטסט היה עלול לעבור על קלט שאין בו מחלוקת מלכתחילה.
    assert len(text.split("\n")) == 1
    assert ast.parse(text).body[-1].lineno == 5

    assert extract_outline(text, "x.py") == {
        "status": "no_outline",
        "reason": "inconsistent_line_endings",
    }


def test_crlf_is_not_refused_because_both_counts_agree_on_it():
    """הצד השני, ובטסט נפרד: CRLF הוא המקרה הנפוץ וחייב להמשיך לעבוד.

    סירוב גורף לכל ``\\r`` היה מבטל את האאוטליין לכל קובץ שנוצר ב-Windows
    — ובלי שום סיבה, כי שם ``split("\\n")`` ו-``ast`` מספרים את אותן
    שורות בדיוק. ההבחנה היא ``\\r`` בודד, לא ``\\r`` בכלל.
    """
    text = "x = 1\r\nx = 2\r\n@deco\r\ndef f():\r\n    pass\r\n"

    # העוגן: השורה ש-``ast`` מצביע עליה היא אותה שורה גם ב-``split("\n")``.
    # זו ההסכמה עצמה, ולא נגזרת ממנה.
    definition = ast.parse(text).body[-1]
    assert text.split("\n")[definition.lineno - 1].strip() == "def f():"

    found = extract_outline(text, "x.py")

    assert found["status"] == "ok"
    assert found["symbols"] == [{"name": "f", "start": 3, "end": 5}]


def test_the_outline_never_points_at_a_line_the_range_read_cannot_reach():
    """המאפיין שמאחורי הסירוב, ולא רק הסירוב עצמו.

    זו הסיבה שהטסט הזה קיים בנוסף לשניים שמעליו: הם מקבעים את ההתנהגות,
    והוא מקבע את **הטענה** — כל שורה שהמפה מחזירה חייבת להיות שורה
    שקריאת טווח יכולה להגיע אליה, כי אחרת המפה חסרת ערך. הוא ייכשל על
    כל מימוש עתידי שיבחר "לתקן" את ה-``IndexError`` בלי לפתור את
    אי-ההסכמה — למשל בהחלפה ל-``splitlines()``, שתחזיר מפה תקינה למראה
    עם שורות שהטווח לא מגיע אליהן.
    """
    from mcp_server.handlers import apply_line_range

    for text in (
        "x = 1\rx = 2\r@deco\rdef f():\r    pass\r",       # CR בודד
        "x = 1\r\n@deco\r\ndef f():\r\n    pass\r\n",      # CRLF
        "x = 1\n@deco\ndef f():\n    pass\n",              # LF
    ):
        found = extract_outline(text, "x.py")
        if found["status"] != "ok":
            continue  # נדחה במפורש — אין מפה, ולכן אין למה להצביע

        for row in found["symbols"]:
            sliced = apply_line_range(text, row["start"], row["end"])

            assert not isinstance(sliced, str), f"{row} נדחה בקריאת טווח"
            assert "def f" in sliced["text"], f"{row} הצביע על טקסט אחר"


def test_deep_nesting_does_not_raise_from_our_side():
    """מחסנית מפורשת ולא רקורסיה: קינון עמוק אינו ``RecursionError`` שלנו."""
    text = "".join(f"{' ' * (4 * i)}def f{i}():\n" for i in range(60))
    text += " " * (4 * 60) + "pass\n"

    result = extract_outline(text, "x.py")

    assert result["status"] == "ok"
    assert result["total"] == 60


# ---------------------------------------------------------------------------
# הצרכן הוא לקוח MCP
#
# ``claude-md-snippets/testing.md`` כלל 1: הבדיקה עוברת דרך אותו ממשק כמו
# הצרכן. הטסטים למעלה בודקים את החילוץ; אלה בודקים את הכלי.
# ---------------------------------------------------------------------------


class _Mirror:
    def __init__(self, text):
        self._text = text

    def get_file_at_commit(self, repo, path, commit, **k):
        return {
            "success": True,
            "file_path": path,
            "resolved_commit": "abc123",
            "is_binary": False,
            "content": self._text,
            "encoding": "utf-8",
            "size": len(self._text),
            "lines": self._text.count("\n") + 1,
        }

    def get_default_branch(self, repo):
        return "main"


def _backend(text):
    from mcp_server.repo_backend import RepoBackend

    return RepoBackend(mirror=_Mirror(text))


_SAMPLE = "".join(f"def f{i}():\n    pass\n\n\n" for i in range(250))


def test_the_tool_returns_an_outline_status_and_a_page():
    out = repo_handlers.get_repo_file(
        _backend(_SAMPLE), repo="r", path="a.py", outline=True
    )

    assert out["status"] == "outline"
    assert out["total"] == 250
    assert len(out["symbols"]) == repo_handlers.OUTLINE_PER_PAGE_DEFAULT


def test_paging_walks_forward_without_gaps_or_repeats():
    backend = _backend(_SAMPLE)

    first = repo_handlers.get_repo_file(
        backend, repo="r", path="a.py", outline=True, page=1, per_page=100
    )["symbols"]
    second = repo_handlers.get_repo_file(
        backend, repo="r", path="a.py", outline=True, page=2, per_page=100
    )["symbols"]

    assert first[-1]["start"] < second[0]["start"]
    assert not ({r["name"] for r in first} & {r["name"] for r in second})


def test_per_page_is_clamped_to_the_outline_ceiling_and_not_the_tree_one():
    """``TREE_PER_PAGE_MAX`` הוא 1000, ורשומת סימבול שוקלת יותר מנתיב."""
    out = repo_handlers.get_repo_file(
        _backend(_SAMPLE), repo="r", path="a.py", outline=True, per_page=99_999
    )

    assert out["per_page"] == repo_handlers.OUTLINE_PER_PAGE_MAX


def test_reading_without_outline_is_untouched():
    """תוספתיות: בלי הפרמטר התשובה היא בדיוק זו של היום."""
    out = repo_handlers.get_repo_file(_backend("def f():\n    pass\n"), repo="r", path="a.py")

    assert out["status"] == "ok"
    assert out["content"] == "def f():\n    pass\n"
    assert "symbols" not in out
    assert "total" not in out


def test_the_outline_and_a_range_read_agree_on_where_a_symbol_lives():
    """המסלול השלם: מפה ← טווח. אם הם לא מסכימים, המפה חסרת ערך."""
    text = "def a():\n    pass\n\n\n@deco\ndef b():\n    return 1\n"
    backend = _backend(text)

    found = repo_handlers.get_repo_file(
        backend, repo="r", path="a.py", outline=True, symbol="b"
    )["symbols"][0]
    body = repo_handlers.get_repo_file(
        backend, repo="r", path="a.py", lines=[found["start"], found["end"]]
    )["content"]

    assert body == "@deco\ndef b():\n    return 1"


def test_an_unsupported_language_reaches_the_caller_as_a_status():
    """**הסיומת כאן הייתה ``.rst``, והטסט התיישן ברגע שנוספה לו תמיכה.**

    זו בדיוק הסחיפה שההערה מעל ``_SCANNERS`` מתריעה נגדה, רק מהצד השני:
    שם רשימה בתיאור שנשארת מאחור, וכאן טסט שנוקב בסיומת שהפכה נתמכת.
    הסיומת נבחרת עכשיו **מתוך** מה שהראוטר אינו מכיר, ולא נכתבת ביד —
    ולכן היא לא יכולה להתיישן שוב בשקט.
    """
    from mcp_server.outline import _SCANNERS

    assert ".md" not in _SCANNERS, "בחר סיומת אחרת שהראוטר אינו מכיר"

    out = repo_handlers.get_repo_file(
        _backend("# Title\n"), repo="r", path="page.md", outline=True
    )

    assert out == {
        "ok": True,
        "file": out["file"],
        "status": "no_outline",
        "reason": "unsupported_language",
    }


# ---------------------------------------------------------------------------
# מול git אמיתי
# ---------------------------------------------------------------------------


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_a_decorated_tool_is_findable_through_a_real_mirror(tmp_path):
    """הטסט שהיה תופס את הפער מלכתחילה, בצורתו הכללית.

    כל הכתיבה תחת ``tmp_path``; אין מחיקה ואין נגיעה בעץ העבודה.
    """
    work = tmp_path / "work"
    work.mkdir()
    (work / "srv.py").write_text(
        "def register(mcp):\n"
        "    @mcp.tool(name='x')\n"
        "    def get_repo_file(path):\n"
        "        return path\n",
        encoding="utf-8",
    )
    _git("init", "-q", "-b", "main", cwd=work)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "add", "-A", cwd=work)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init", cwd=work)

    mirrors = tmp_path / "mirrors"
    mirrors.mkdir()
    subprocess.run(
        ["git", "clone", "--quiet", "--mirror", str(work), str(mirrors / "demo.git")],
        check=True,
        capture_output=True,
    )

    from mcp_server.repo_backend import RepoBackend
    from services.git_mirror_service import GitMirrorService

    backend = RepoBackend(mirror=GitMirrorService(base_path=str(mirrors)))
    out = backend.get_file(repo="demo", path="srv.py", outline=True)

    names = {row["name"] for row in out["symbols"]}
    assert "register.get_repo_file" in names
    found = next(r for r in out["symbols"] if r["name"] == "register.get_repo_file")
    assert found["start"] == 2  # שורת ה-``@mcp.tool``, לא ה-``def``


# ---------------------------------------------------------------------------
# נרמול הקלט
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("suffix", [".py", ".PY", ".Py", ".pyi", ".PYI"])
def test_a_python_file_is_recognised_whatever_the_case_of_its_suffix(suffix):
    """``.pyi`` הוא פייתון תקין, והוא נפוץ הרבה יותר מסיומת באותיות גדולות."""
    assert extract_outline("def f():\n    pass\n", f"mod{suffix}")["status"] == "ok"


def test_a_unicode_name_is_matched_case_insensitively():
    """``lower`` מפספסת מיפויים של יותר מתו אחד; ``casefold`` לא."""
    assert _names("def straße():\n    pass\n", symbol="STRASSE") == ["straße"]


def test_a_multiline_parenthesised_decorator_still_anchors_at_the_at_sign():
    """``d.lineno`` הוא שורת ה**ביטוי**, לא שורת ה-``@``.

    בכתיב הרגיל הם זהים. ב-``@(`` עם ירידת שורה הביטוי מתחיל שורה מאוחר
    יותר, וטווח שנגזר מהאאוטליין היה מחמיץ את השורה הראשונה של הסימבול.
    התחביר הזה אינו מופיע בריפו אפילו פעם אחת, אבל התיקון הוא ארבע שורות
    בלי תלות חדשה — זול יותר מלתעד מגבלה ידועה.
    """
    text = "@(\n    deco\n)\ndef f():\n    pass\n"

    assert extract_outline(text, "x.py")["symbols"][0]["start"] == 1


def test_an_undecorated_symbol_is_not_dragged_backwards():
    """הסריקה אחורה רצה רק כשיש מעטר, ולא בולעת שורות שכנות."""
    text = "@deco\ndef a():\n    pass\n\n\ndef b():\n    pass\n"

    symbols = extract_outline(text, "x.py")["symbols"]

    assert symbols[0]["start"] == 1
    assert symbols[1]["start"] == 6


# ---------------------------------------------------------------------------
# העימוד — בטוח בהוכחה, לא בתקווה
# ---------------------------------------------------------------------------


#: תו CJK תופס שלושה בתים ב-UTF-8. זה בדיוק המקרה שהוכחה שנשענה על
#: ספירת **תווים** פספסה.
_CJK = "\u5b57"


def _wide_symbol(index: int) -> str:
    return "def " + _CJK * 181 + f"{index}():\n    pass\n"


def test_an_oversized_page_is_rejected_and_never_silently_trimmed():
    """הגרסה הקודמת "הוכיחה" שעמוד נכנס בתקציב על ידי חסימת אורך השם
    ב-200 **תווים**. זה נשבר בשני מקומות: שם ב-CJK הוא שלושה בתים לתו,
    כך שעמוד מקסימלי הגיע ל-323,000 בתים מול תקציב של 256,000; והקיצוץ
    הרס את הזהות. עכשיו נמדדים בתים אמיתיים, והעמוד נדחה במקום להיחתך.
    """
    text = "".join(_wide_symbol(i) for i in range(500))

    out = repo_handlers.get_repo_file(
        _backend(text), repo="r", path="a.py", outline=True, per_page=500
    )

    assert out["ok"] is False
    assert out["error"] == "page_too_large"
    assert out["bytes"] > out["max"] == answer_size.OUTPUT_BYTE_BUDGET


def test_a_smaller_page_of_the_same_file_succeeds_and_fits():
    """הדחייה אומרת לקורא מה לעשות, וזה באמת עובד."""
    import json

    text = "".join(_wide_symbol(i) for i in range(500))

    out = repo_handlers.get_repo_file(
        _backend(text), repo="r", path="a.py", outline=True, per_page=100
    )

    assert out["status"] == "outline"
    serialized = json.dumps(out["symbols"], ensure_ascii=False).encode("utf-8")
    assert len(serialized) <= answer_size.OUTPUT_BYTE_BUDGET


def test_a_long_name_keeps_its_identity_so_the_filter_still_finds_it():
    """קיצוץ השם שבר את ``symbol=``: חיפוש בשם המלא החזיר אפס תוצאות.

    מזהה שנחתך אינו מזהה, ושני שמות ארוכים ושונים היו יכולים להתנגש בו.
    """
    deep = "".join(f"{' ' * (4 * i)}def name{i}():\n" for i in range(60))
    deep += " " * (4 * 60) + "pass\n"
    full = ".".join(f"name{i}" for i in range(60))

    assert len(full) > 200
    assert _names(deep, symbol=full) == [full]


def test_no_symbol_is_unreachable_across_pages():
    """המאפיין שהעימוד קיים בשבילו: איחוד כל העמודים הוא כל הסימבולים."""
    backend = _backend(_SAMPLE)
    seen = []
    for page in range(1, 6):
        seen += repo_handlers.get_repo_file(
            backend, repo="r", path="a.py", outline=True, page=page, per_page=50
        )["symbols"]

    every = repo_handlers.get_repo_file(
        backend, repo="r", path="a.py", outline=True, per_page=500
    )["symbols"]

    assert seen == every[: len(seen)]
    assert len(seen) == 250


@pytest.mark.parametrize("page", [0, -5, "x", None, 1.5])
def test_a_direct_caller_cannot_slice_with_a_bad_page(page):
    """``get_file`` הוא API ציבורי, ולא רק מה שהמטפל קורא לו.

    זו בדיוק ההגנה ש-``list_tree`` עושה בכוונה, עם הערה כתובה, ושמסלול
    האאוטליין דילג עליה.
    """
    from mcp_server.repo_backend import RepoBackend

    backend = RepoBackend(mirror=_Mirror(_SAMPLE))

    out = backend.get_file(repo="r", path="a.py", outline=True, page=page)

    assert out["page"] == 1
    assert out["symbols"][0]["name"] == "f0"


@pytest.mark.parametrize("per_page", ["x", None, [1]])
def test_a_non_numeric_per_page_falls_back_to_the_default(per_page):
    from mcp_server.repo_backend import RepoBackend

    backend = RepoBackend(mirror=_Mirror(_SAMPLE))

    out = backend.get_file(repo="r", path="a.py", outline=True, per_page=per_page)

    assert out["per_page"] == repo_handlers.OUTLINE_PER_PAGE_DEFAULT


@pytest.mark.parametrize("per_page", [0, -1])
def test_a_non_positive_per_page_becomes_the_smallest_valid_page(per_page):
    """אותה נוסחה בדיוק כמו ב-``list_tree``, ובכוונה.

    אפס אינו "לא מספר" — הוא מספר מחוץ לתחום, ולכן הוא נצבט לגבול הקרוב
    ולא נופל לברירת המחדל. יישור למוסכמה של הקובץ עדיף על התנהגות שנייה
    שנראית סבירה לבדה.
    """
    from mcp_server.repo_backend import RepoBackend

    backend = RepoBackend(mirror=_Mirror(_SAMPLE))

    out = backend.get_file(repo="r", path="a.py", outline=True, per_page=per_page)

    assert out["per_page"] == 1
    assert len(out["symbols"]) == 1


def test_the_response_does_not_carry_a_truncated_flag():
    """שדה שתמיד ``false`` מסמן משהו אחר ממה שאותה מילה מסמנת בכלי השכן.

    ב-``list_repo_tree`` ``truncated`` פירושו "התקציב חתך בתוך העמוד".
    כאן אין חיתוך, ולכן אין שדה — ``total`` הוא מה שאומר אם יש עוד עמודים.
    """
    out = repo_handlers.get_repo_file(
        _backend(_SAMPLE), repo="r", path="a.py", outline=True
    )

    assert "truncated" not in out


# ---------------------------------------------------------------------------
# ``lines`` ו-``outline`` אינם מצטברים
# ---------------------------------------------------------------------------


def test_asking_for_both_a_range_and_an_outline_is_rejected():
    """התעלמות שקטה מפרמטר שהקורא העביר היא הכשל השקט מהצד השני.

    הוא היה מקבל תשובה תקינה, בלי שום סימן שהטווח שביקש לא נקרא.
    """
    out = repo_handlers.get_repo_file(
        _backend(_SAMPLE), repo="r", path="a.py", outline=True, lines=[1, 5]
    )

    assert out == {"ok": False, "error": "outline_and_lines"}


@pytest.mark.parametrize(
    ("label", "text"),
    [
        ("comment", "@(\n    # note\n    deco\n)\ndef f():\n    pass\n"),
        ("blank", "@(\n\n    deco\n)\ndef f():\n    pass\n"),
    ],
)
def test_a_decorator_split_by_a_comment_or_blank_line_still_anchors_at_the_at_sign(
    label, text
):
    """הסריקה אחורה מדלגת על שורות ריקות והערות, אבל רק אם היא נוחתת על ``@``."""
    assert extract_outline(text, "x.py")["symbols"][0]["start"] == 1


def test_a_leading_comment_does_not_drag_an_undecorated_symbol_backwards():
    """הדילוג לא בולע שורות כשאין ``@`` בסוף המסלול."""
    text = "# a note\n\ndef f():\n    pass\n"

    assert extract_outline(text, "x.py")["symbols"][0]["start"] == 3


# ---------------------------------------------------------------------------
# HTML / Jinja
#
# תבנית Jinja אינה HTML תקין, וזה לא פגם: תגית שנפתחת בענף אחד של
# ``{% if %}`` ונסגרת באחר היא הכתיב הרגיל. פרסר DOM "מתקן" את זה בשקט
# ומחזיר שורות שאינן במקום; סורק טוקנים שטוח לא מנסה לאזן ולכן לא משקר.
# ---------------------------------------------------------------------------

_TEMPLATES = _REPO_ROOT / "webapp" / "templates"


def _html(text, **kw):
    return extract_outline(text, "page.html", **kw)


def test_a_nested_tag_without_an_id_does_not_close_the_one_that_has_it():
    """המבחן שמסוגל להיכשל, ולכן הוא ראשון.

    מימוש שדוחף למחסנית **רק** אלמנטים בעלי ``id`` אך שולף על כל תגית
    סוגרת נראה זהה כמעט תמיד. הוא נשבר בדיוק כאן: התגית הסוגרת הפנימית
    שולפת את ``#a`` ונותנת לו את שורה 2 במקום 3. מעקב העומק חייב להיות
    שלם גם כשהדיווח מסונן.
    """
    symbols = _html('<div id="a">\n<div></div>\n</div>\n')["symbols"]

    assert symbols == [{"name": "div#a", "start": 1, "end": 3}]


def test_a_tag_written_inside_a_javascript_string_is_not_a_symbol():
    """``base.html`` מכיל בדיוק את זה בבניית רשימת הקבצים האחרונים,
    ולכן זה לא תרחיש מומצא:

        '  <div class="modal-body" id="recentFilesList">' +

    הוא יושב בתוך בלוק ``<script>``, ומפה שסופרת אותו כאלמנט מפנה לשורה
    שאין בה תגית.
    """
    text = '<script>\nvar h = \'<div id="row">\';\nfunction go() {}\n</script>\n'

    names = [row["name"] for row in _html(text)["symbols"]]

    assert "div#row" not in names
    assert "go" in names, "הפונקציה שאחרי המחרוזת נבלעה"


def test_a_definition_written_inside_a_javascript_string_is_not_a_function():
    """מה שמצב המחרוזת באמת מונע, ובטסט משלו.

    הטסט שמעליו מקבע התנהגות אמיתית, אבל אינו רגיש למצב המחרוזת: תגית
    בתוך בלוק ``<script>`` אינה נכנסת למפה כי הבלוק כולו נקרא כטקסט
    גולמי, ולא בגלל המחרוזת. הרגישות היא כאן — ``function`` שכתוב בתוך
    מחרוזת אינו הגדרה, ובלי המצב הוא היה נספר.
    """
    text = '<script>\nvar s = "function fake() {}";\nfunction real() {}\n</script>\n'

    names = [row["name"] for row in _html(text)["symbols"]]

    assert names == ["script", "real"]


def test_dead_code_inside_comments_never_enters_the_map():
    """שני סוגי ההערות, ושתיהן רב-שורתיות ב-``base.html``."""
    text = (
        '<!-- <div id="dead">\n'
        '     <div id="alsodead"></div> -->\n'
        '{# <div id="jinjadead"></div> #}\n'
        '<div id="live"></div>\n'
    )

    assert [row["name"] for row in _html(text)["symbols"]] == ["div#live"]


def test_tags_unbalanced_across_if_branches_neither_raise_nor_shift_lines():
    """הכתיב הרגיל בתבנית, ולכן הוא לא יכול להפיל את הסריקה.

    ``<div id="x">`` נפתח בענף אחד ואינו נסגר בו. תגית סוגרת בלי התאמה
    אסור לה לרוקן את המחסנית — אחרת כל שורות ה-``end`` שמתחת מוסטות.
    ``#x`` מדווח עד סוף הקובץ, וזו התשובה הכנה: הוא באמת לא נסגר.
    """
    # ``span`` ולא ``div`` שני, ובכוונה: כששני הפתוחים הם מאותו סוג, גם
    # שליפה עיוורת מראש המחסנית פוגעת במקרה בנכון. כאן ה-``</div>``
    # מדלג מעל ה-``span`` שמעליו, וזה מה שמפריד בין השתיים.
    text = (
        "{% if a %}\n"
        '<div id="x">\n'
        "{% else %}\n"
        '<span id="y">\n'
        "{% endif %}\n"
        "</div>\n"
        '<div id="after"></div>\n'
    )

    symbols = _html(text)["symbols"]

    assert {row["name"]: (row["start"], row["end"]) for row in symbols} == {
        # ``#x`` נסגר על ידי ה-``</div>``, וה-``span`` שנפתח בענף השני
        # ולא נסגר מדווח עד אותה שורה — לא נזרק ולא מסיט.
        "div#x": (2, 6),
        "span#y": (4, 6),
        "div#after": (7, 7),
    }


def test_a_closing_script_tag_inside_a_js_string_still_ends_the_block():
    """כלל שקט, ולכן הוא מקובע ולא רק כתוב.

    נמדד מול Chromium: ``<script>var s = "</script>";</script>`` מחזיר
    תוכן אלמנט של ``'var s = "'`` — האלמנט **נגמר בתוך המחרוזת**, וכל
    השאר הופך לטקסט HTML. המפרט אומר את אותו דבר במפורש ומורה לכתוב
    ``\\x3C/script`` בתוך literals.

    המימוש האינטואיטיבי הוא ההפוך — לחפש את הסוגר תוך כיבוד מחרוזות —
    והוא **לא זורק שגיאה**, רק מותח את הבלוק עד הסוגר הבא. כאן זה היה
    ``end=4`` במקום 2, ו-``after`` היה נספר כפונקציה למרות שאינו קוד.
    """
    text = '<script>\nvar s = "</script>";\nfunction after() {}\n</script>\n'

    symbols = _html(text)["symbols"]

    assert symbols == [{"name": "script", "start": 1, "end": 2}]


def test_a_regex_literal_holding_a_quote_does_not_swallow_the_code_after_it():
    """``base.html`` מכיל ``.replace(/"/g, ...)`` בשלושה מקומות.

    בלי מצב ל-regex literal, המרכאה שבתוכו פותחת מחרוזת ובולעת את הקוד
    עד המרכאה הבאה — כלומר ``b`` נעלמת מהמפה בשקט.
    """
    text = (
        "<script>\n"
        "function a() { return x.replace(/\"/g, ''); }\n"
        "function b() {}\n"
        "</script>\n"
    )

    names = [row["name"] for row in _html(text)["symbols"]]

    assert names == ["script", "a", "b"]


@pytest.mark.parametrize(
    ("attribute", "scanned"),
    [
        ("", True),
        (' type="module"', True),
        (' type="text/javascript"', True),
        (' type="TEXT/JAVASCRIPT"', True),
        (' type="application/json"', False),
        (' type="importmap"', False),
        # ``essence match`` — פרמטר אחרי הסוג פוסל אותו. נמדד ב-Chromium:
        # סקריפט כזה **אינו רץ**.
        (' type="text/javascript; charset=utf-8"', False),
    ],
)
def test_only_a_javascript_script_block_is_scanned_for_functions(attribute, scanned):
    """``base.html`` מכיל ארבעה ``application/json`` ושני ``module``.

    בלוק נתונים שנסרק כקוד מייצר סימבולים ממחרוזות שבמקרה נראות כהגדרות.
    רשימת ה-MIME types נלקחה מ-``mimesniff.spec.whatwg.org`` ואומתה
    אחת-אחת מול Chromium.
    """
    text = f"<script{attribute}>\nfunction f() {{}}\n</script>\n"

    names = [row["name"] for row in _html(text)["symbols"]]

    assert ("f" in names) is scanned


@pytest.mark.parametrize("tag", ["br", "img", "input", "meta", "link", "hr", "param"])
def test_a_void_element_is_never_pushed_onto_the_stack(tag):
    """אלמנט void שנדחף למחסנית לא ייסגר לעולם ויסיט את מי שמעליו.

    ``param`` כאן בכוונה: WHATWG הוציא אותו מרשימת ה-void כמיושן,
    ו-Chromium **עדיין** מתייחס אליו כך — נמדד. הקלט הוא קובץ שמישהו
    כתב, ומי שכתב ``<param>`` בתבנית ישנה התכוון ל-void.
    """
    # ל-void **יש** ``id`` כאן, ובכוונה: בלי ``id`` הוא נשלף בשקט יחד עם
    # העוטף והתוצאה זהה בשני המימושים. ההבדל נראה רק בשורת ה-``end``
    # שלו — 2 כשהוא void, 3 כשהוא נדחף למחסנית וממתין לסוגר שלא יבוא.
    text = f'<div id="outer">\n<{tag} id="inner">\n</div>\n'

    symbols = _html(text)["symbols"]

    assert {row["name"]: (row["start"], row["end"]) for row in symbols} == {
        "div#outer": (1, 3),
        f"{tag}#inner": (2, 2),
    }


def test_an_attribute_value_containing_an_angle_bracket_does_not_split_the_tag():
    """``<div title="a > b">`` הוא תגית אחת.

    חיפוש ``>`` בלי לכבד מחרוזות היה חותך אותה באמצע, וכל מה שאחריה היה
    נקרא כטקסט — כולל תגיות אמיתיות שהיו נעלמות מהמפה.
    """
    text = '<div title="a > b" id="real">\n</div>\n<div id="after"></div>\n'

    names = [row["name"] for row in _html(text)["symbols"]]

    assert names == ["div#real", "div#after"]


def test_the_jinja_keyword_and_its_argument_are_read_from_the_same_string():
    """באג שנתפס על הקובץ האמיתי: ``block content`` חזר כ-``block k``.

    החיפוש רץ על מחרוזת מנוקה וה-slice על המקורית, וההיסט של ה-``strip``
    הזיז את הגבול בדיוק במספר הרווחים שהוסרו.
    """
    text = (
        '{% extends "base.html" %}\n'
        "{% block content %}\n"
        "{% if x %}\n"
        "{% endif %}\n"
        "{% endblock %}\n"
        "{% macro nv(value) -%}\n"
        "{%- endmacro %}\n"
        '{% include "y.html" %}\n'
    )

    symbols = _html(text)["symbols"]

    assert {row["name"]: (row["start"], row["end"]) for row in symbols} == {
        "extends base.html": (1, 1),
        "block content": (2, 5),
        "macro nv": (6, 7),
        "include y.html": (8, 8),
    }


def test_an_endif_does_not_close_the_block_that_opened_before_it():
    """``{% endif %}`` שסוגר ``{% block %}`` היה נותן לו טווח קצר מדי.

    בתבניות שיורשות מ-``base.html`` ``{% if %}`` יושב כמעט תמיד בתוך
    ``{% block %}`` — למשל ב-``{% block content %}`` של ``files.html``.
    """
    text = "{% block outer %}\n{% if a %}\n{% endif %}\n{% endblock %}\n"

    symbols = _html(text)["symbols"]

    assert symbols == [{"name": "block outer", "start": 1, "end": 4}]


# ---------------------------------------------------------------------------
# קבצים אמיתיים
# ---------------------------------------------------------------------------


def test_every_function_in_the_real_base_template_is_found():
    """``base.html`` הוא הקריטריון: התבנית שכל עמוד יורש ממנה, באורך אלפי שורות.

    המונה כאן נגזר ממקור אחר לגמרי — חיפוש טקסטואלי על שלוש הצורות
    שמופיעות בקובץ — ולא מהסורק. הן זרות זו לזו מספיק כדי שהתאמה ביניהן
    לא תהיה טאוטולוגיה.
    """
    path = _TEMPLATES / "base.html"
    if not path.exists():  # pragma: no cover
        pytest.skip("base.html לא קיים")
    text = path.read_text(encoding="utf-8")

    declared = set(re.findall(r"(?:^|[^\w.$])function\s+([A-Za-z_$][\w$]*)\s*\(", text))
    assigned = set(re.findall(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
                              r"(?:async\s+)?(?:function\b|\([^)]*\)\s*=>)", text))

    found = {row["name"] for row in _js_symbols(text)}

    # **חסם עליון, לא שוויון** — ובדיוק מאותה סיבה שהמונה של ``id="``
    # הוא חסם: הביטוי ``\([^)]*\)\s*=>`` עוצר ב-``)`` הראשון, ולכן הוא
    # מתאים גם ל-IIFE — ``const x = (() => {...})()`` — שאינו הגדרת
    # פונקציה אלא הצבה של הערך שהיא החזירה. ב-``base.html`` יש כזה:
    # ``localKill``, שמחזיר בוליאני.
    #
    # כל הפרש חייב הסבר, ולא "בערך נכון": השם שנדחה חייב להיות כתוב
    # בקובץ כ-IIFE. פונקציה אמיתית שתיעלם תיפול כאן.
    assert found <= declared | assigned

    for rejected in (declared | assigned) - found:
        assert re.search(rf"\b{re.escape(rejected)}\s*=\s*\(\s*\(", text), \
            f"{rejected!r} נעדר מהמפה ואינו IIFE"


def test_no_script_block_is_returned_as_one_opaque_symbol():
    """הקריטריון שהוגדר מראש ככישלון.

    ב-``base.html`` יש בלוק סקריפט בן מאות שורות. אם הוא מוחזר כסימבול
    אחד, המפה נותנת גבול ולא ניווט — היא לא ירדה לרזולוציה שעורכים בה.
    """
    path = _TEMPLATES / "base.html"
    if not path.exists():  # pragma: no cover
        pytest.skip("base.html לא קיים")

    symbols = extract_outline(path.read_text(encoding="utf-8"), str(path))["symbols"]
    blocks = [row for row in symbols if row["name"].startswith("script")]
    biggest = max(blocks, key=lambda row: row["end"] - row["start"])

    assert biggest["end"] - biggest["start"] > 200, "הקובץ השתנה — אין בלוק גדול"

    inside = [
        row for row in symbols
        if biggest["start"] < row["start"] <= biggest["end"]
        and not row["name"].startswith(("script", "style"))
        and "#" not in row["name"]
    ]

    assert len(inside) >= 10, f"{biggest} הוחזר כבלוק אטום"


def test_the_ids_found_are_exactly_the_real_ones_and_not_those_in_strings():
    """המונה הטקסטואלי הוא **חסם עליון**, לא ציפייה.

    ``grep`` על ``id="`` סופר גם ``data-theme-id`` (כי ``-`` הוא גבול
    מילה) וגם ``id=`` בתוך מחרוזות JS. הסורק חייב להחזיר **פחות**, וכל
    הפרש חייב להיות מוסבר — לא "בערך נכון".
    """
    path = _TEMPLATES / "base.html"
    if not path.exists():  # pragma: no cover
        pytest.skip("base.html לא קיים")
    text = path.read_text(encoding="utf-8")

    upper_bound = set(re.findall(r'\bid="([^"]*)"', text))
    # **מה שיושב בתוך בלוק ``<style>`` אינו עוגן HTML.** סלקטור מזהה
    # ב-CSS (``#foo``) נראה בדיוק כמו ``tag#id``, ולכן ההפרדה היא לפי
    # טווח ולא לפי הימצאות ``#`` — אותו תיקון שורש כמו ב-``_inside``.
    # תווית הבלוק ``style#x`` עצמה **כן** נשארת: היא עוגן HTML אמיתי,
    # וה-``start`` שלה שווה לתחילת הטווח ולכן אינה נחשבת "בתוכו".
    in_css = {
        (row["name"], row["start"]) for row in _inside(text, "style")
    }
    found = {
        row["name"].split("#", 1)[1]
        for row in extract_outline(text, str(path))["symbols"]
        if "#" in row["name"] and (row["name"], row["start"]) not in in_css
    }

    assert found < upper_bound, "הסורק לא סינן כלום — או שהוא ממציא"

    for rejected in upper_bound - found:
        # כל דחייה היא או תכונה שאינה ``id``, או ערך שנבנה בזמן ריצה
        # (Jinja או template literal) — ואף אחד מהם אינו עוגן שאפשר לנווט אליו.
        assert "{{" in rejected or "${" in rejected or f'data-{rejected}' in text \
            or f'-id="{rejected}"' in text or f"id=\"{rejected}\"' " in text \
            or f"id=\"{rejected}\">' " in text, f"דחייה לא מוסברת: {rejected!r}"


@pytest.mark.parametrize(
    "relative", ["base.html", "components/editor_components.html", "admin_mcp.html"]
)
def test_a_real_template_yields_a_map_without_raising(relative):
    """שלושה קבצים שנבחרו לפי מה שיש בהם ולא באקראי.

    ``base.html`` אינו מכיל אף ``{% macro %}`` — כל העשרה בפרויקט יושבים
    בשני האחרים — ולכן הוא לבדו לא מכסה אותם. ``admin_mcp.html`` הוא
    היחיד עם whitespace control (``{%- ... -%}``).
    """
    path = _TEMPLATES / relative
    if not path.exists():  # pragma: no cover
        pytest.skip(f"{relative} לא קיים")

    found = extract_outline(path.read_text(encoding="utf-8"), str(path))

    assert found["status"] == "ok"
    assert found["total"] > 0
    for row in found["symbols"]:
        assert row["start"] <= row["end"], row


# ---------------------------------------------------------------------------
# ארבעת הבאגים בסורק ה-JavaScript, ושלושת המונים שהיו תופסים אותם
#
# הטסט הקודם על ``base.html`` עבר למרות 136 טווחים שגויים ושלוש פונקציות
# שנעלמו, משתי סיבות נפרדות: הוא סופר **כמות** ולא בודק טווח, והוא רץ על
# **קובץ אחד**. שני החורים נסגרים כאן.
# ---------------------------------------------------------------------------


def _inside(text, tag):
    """הסימבולים שיושבים **בתוך** בלוק ``<script>`` או ``<style>``.

    **ההפרדה היא לפי טווח שורות ולא לפי צורת השם, וזה תיקון שורש.** קודם
    היא נעשתה בשלילה — "אין ``#`` ואינו מתחיל ב-``script``" — וזה עבד רק
    כל עוד הדבר היחיד שנראה כמו מזהה בתוך בלוק היה שם של פונקציה.
    מהרגע שגם CSS נסרק, סלקטור כמו ``.card`` נראה בדיוק כמו שם של
    פונקציה, וסינון לפי צורה היה מכניס אותו לרשימת ההגדרות של JavaScript
    ומפיל את מוני ה-JS על ראיה שגויה.

    **ושמות התוויות נגזרים מהטקסט הגולמי ולא מצורת השם.** ``startswith``
    נראה נכון וכבר נמדד ככשל: סימבול פנימי בבלוק שיש לו ``id`` נושא
    תחילית, ולכן ``style#user-custom-theme.:root[data-theme="custom"]``
    **גם הוא** מתחיל ב-``style#`` — כלומר תוכן הבלוק היה מסווג כתווית
    שלו ונעלם מכל המונים שנשענים על הפונקציה הזאת. כאן שמות התוויות
    האפשריות נבנים מערכי ה-``id`` שיושבים בתגיות עצמן, וההשוואה היא
    לקבוצה סגורה.

    **וההחרגה היא לפי זהות ולא לפי מספר שורה**: הצורה הקודמת השוותה
    ``first < start`` ולכן החריגה כל מה שיושב על שורת התגית הפותחת.
    תבנית שכתובה ``<style>.card { … }`` בשורה אחת הייתה מאבדת שם את
    הסימבול הראשון — אפס מופעים בקורפוס היום, ובאג באפס מופעים הוא
    עדיין באג.
    """
    rows = extract_outline(text, "page.html")["symbols"]
    names = {tag}
    for found in re.finditer(rf"<{tag}\b[^>]*>", text, re.IGNORECASE):
        anchor = re.search(r"""\bid\s*=\s*["']?([^"'>\s]*)""", found.group(0))
        if anchor:
            names.add(f"{tag}#{anchor.group(1)}")

    labels = [row for row in rows if row["name"] in names]
    label_ids = {id(row) for row in labels}
    spans = [(row["start"], row["end"]) for row in labels]
    return [
        row for row in rows
        if id(row) not in label_ids
        and any(first <= row["start"] <= last for first, last in spans)
    ]


def _js_symbols(text):
    """רק הגדרות הפונקציות שבבלוקי ``<script>``."""
    return _inside(text, "script")


def test_a_default_parameter_value_does_not_close_the_function_at_its_signature():
    """באג 1 — הנפוץ מכולם: 136 מתוך 841 ההגדרות בכל התבניות.

    ``function f(a, opts = {})`` מכיל ``{`` שאינו פותח את גוף הפונקציה.
    העומק נלכד ברגע ההתאמה, כשהסורק עדיין **בתוך רשימת הפרמטרים**, ולכן
    ה-``}`` שסוגר את ברירת המחדל סגר את הפונקציה כולה. נמדד על
    ``openWizard`` ב-``base.html`` חזר עם ``end == start`` על שורת
    החתימה במקום להגיע לסוף הגוף, 33 שורות מתחת — וכך גם
    ``closeWizard``, ``maybeOpen`` ו-``startTour``.

    זה בדיוק השדה שכל הפיצ'ר קיים בשבילו — ממנו נגזר ה-``lines=`` הבא.
    """
    text = ("<script>\n"
            "function openWizard(reason, opts = {}) {\n"
            "  a();\n"
            "}\n"
            "function next() {}\n"
            "</script>\n")

    assert _js_symbols(text) == [
        {"name": "openWizard", "start": 2, "end": 4},
        {"name": "next", "start": 5, "end": 5},
    ]


def test_a_destructured_parameter_is_not_a_body_either():
    """אותו שורש, צורה שנייה: ``{`` של destructuring גם הוא בחתימה."""
    text = "<script>\nfunction draw({ x, y }) {\n  paint();\n}\n</script>\n"

    assert _js_symbols(text) == [{"name": "draw", "start": 2, "end": 4}]


def test_a_brace_inside_a_template_substitution_does_not_end_the_string():
    """באג 2 — פונקציות **נעלמות מהמפה לגמרי**, וזה גרוע מטווח שגוי.

    ``nesting`` עלה רק על ``${`` וירד על כל ``}``, ולכן אובייקט בתוך
    ``${...}`` הוריד אותו לאפס בטרם עת. משם ה-backtick הבא נקרא כסוגר של
    המחרוזת החיצונית, והסורק המשיך לקרוא טקסט כאילו הוא קוד.

    שלוש פונקציות אמיתיות אבדו כך: ``renderStoryCell``,
    ``renderAiExplainCell`` ו-``executedFunction``.
    """
    text = "<script>\nvar h = `${ {a: 1}.a }`;\nfunction real() {}\n</script>\n"

    assert [row["name"] for row in _js_symbols(text)] == ["real"]


def test_a_string_inside_a_template_substitution_does_not_end_it_either():
    """נגזרת של אותו תיקון: ``}`` בתוך מחרוזת מקוננת אינו סוגר את ``${``."""
    text = "<script>\nvar h = `${ f('}') }`;\nfunction real() {}\n</script>\n"

    assert [row["name"] for row in _js_symbols(text)] == ["real"]


@pytest.mark.parametrize(
    ("label", "before"),
    [("string", 'var s = "abc"'), ("call", "init()"), ("index", "var x = arr[0]")],
)
def test_a_definition_after_a_value_without_a_semicolon_is_still_found(label, before):
    """באג 3 — משתנה אחד ששירת שתי שאלות שונות.

    ``previous`` היה התו הלא-רווח האחרון. ל-regex זו השאלה **הנכונה**
    (``x /2`` הוא חילוק), אבל לגבול מזהה צריך את התו ה**צמוד**. לכן
    הגדרה שישבה אחרי ערך בלי נקודה-פסיק נחסמה: הטוקן האחרון היה ``c``
    או ``)`` או ``]``, והבדיקה החליטה שאנחנו באמצע מזהה.

    0 מופעים בתבניות היום, אבל **כן** ב-JS עצמאי: ``editor-manager.js``
    החזיר שלושה סימבולים בלבד.
    """
    text = f"<script>\n{before}\nfunction foo() {{ return 1; }}\n</script>\n"

    assert [row["name"] for row in _js_symbols(text)] == ["foo"]


def test_a_word_ending_in_function_is_still_not_a_definition():
    """הצד השני של אותו תיקון: הגבול חייב להמשיך לחסום.

    בדיקה על התו הצמוד מרחיבה את מה שנתפס, ולכן הטסט הזה מוודא שהיא לא
    הרחיבה יותר מדי — ``myfunction`` אינו ``function``.
    """
    text = "<script>\nvar myfunction = 1;\nvar xfunction foo() {}\n</script>\n"

    assert _js_symbols(text) == []


def test_a_character_whose_lowercase_is_longer_does_not_shift_the_script_boundary():
    """באג 4 — התיקון הזה הוא היחיד שנכנס בזכות ההקצאה ולא בזכות באג נצפה.

    החיפוש רץ על ``text.lower()`` והאינדקס שחזר שימש לחיתוך ולספירת
    שורות ב-``text`` המקורי. ``str.lower()`` יכול לשנות **אורך**:
    ``İ`` (U+0130, I טורקית עם נקודה) הופך לשני תווים. בתבניות הפרויקט
    אין היום אף תו כזה, ולכן הבאג אינו ניתן להגעה — וזו בדיוק הסיבה
    שה-fixture הזה קיים. בלעדיו התיקון נכון היום ויוחזר בשקט בעוד שנה.

    לפני התיקון, על הקלט הזה: ה-``script`` דווח עם ``end: 5`` במקום 4,
    ו-``div#x`` **נעלם מהמפה לגמרי**.
    """
    assert len("İ".lower()) == 2, "התו כבר לא משנה אורך — הטסט איבד את מה שהוא בודק"

    text = ("İ" * 20 + "\n"
            "<script>\n"
            "function f() {}\n"
            "</script>\n"
            '<div id="x">\n'
            "</div>\n")

    assert extract_outline(text, "page.html")["symbols"] == [
        {"name": "script", "start": 2, "end": 4},
        {"name": "f", "start": 3, "end": 3},
        {"name": "div#x", "start": 5, "end": 6},
    ]


def test_an_assignment_of_a_call_result_is_not_reported_as_a_function():
    """נמצא על ידי המונה, ולא על ידי מי שכתב את הרג'קס.

    ``const md = (a ? b : (() => ({x})))({...})`` הוא הצבה של תוצאת
    קריאה. הרג'קס התאים לו כי ``[^)]*`` עצר ב-``)`` הראשון ומצא ``=>``
    אחריו. כיבוד רמת קינון אחת פותר, ובדרך גם מרוויח: ``(a, b = (1)) =>``
    נתפס עכשיו ולא היה נתפס קודם.
    """
    text = "<script>\nconst md = (w.x ? w.x : (() => ({r: 1})))({b: true});\n</script>\n"

    assert _js_symbols(text) == []

    nested = "<script>\nconst k = (a, b = (1)) => a;\n</script>\n"
    assert [row["name"] for row in _js_symbols(nested)] == ["k"]


# ---------------------------------------------------------------------------
# שלושת המונים
#
# אף אחד מהם אינו מיותר, ולא ניתן להחליף אחד בשני: פונקציה שנעלמה מהמפה
# אין לה טווח, ולכן מונה הטווחים עיוור אליה לחלוטין. שניים מהם רצים על
# **כל** התבניות ולא על ``base.html`` בלבד — זה החור שאפשר לבאגים לשרוד.
# ---------------------------------------------------------------------------


def _templates():
    """כל התבניות. **תיקייה שקיימת ומחזירה אפס קבצים היא כישלון, לא דילוג.**

    דילוג הוא הדבר הנכון רק כשאין תיקיית תבניות בכלל — למשל בהתקנה
    חלקית. תיקייה שקיימת וריקה פירושה שמשהו נשבר, ודילוג עליה מחביא
    בדיוק את מה שהמונים שלמטה קיימים כדי לתפוס.
    """
    if not _TEMPLATES.is_dir():  # pragma: no cover - הריפו תמיד מכיל אותה
        pytest.skip(f"{_TEMPLATES} אינה קיימת")
    found = sorted(_TEMPLATES.rglob("*.html"))

    assert found, f"{_TEMPLATES} קיימת אך אין בה תבניות"

    return found


def test_a_function_that_opens_a_body_on_its_line_never_ends_on_that_line():
    """מונה 1 — תופס את באג 1, על כל התבניות.

    הטענה נגזרת מהטקסט ולא מהמימוש: שורה שנגמרת ב-``{`` פותחת גוף, ולכן
    הגוף נמשך לפחות לשורה הבאה. אין כאן סף ואין חריגים.

    ריצת בקרה על הקוד שלפני התיקון: **68 מתוך 773**. אחריו: 0 מתוך 771.
    """
    broken = []
    for path in _templates():
        lines = path.read_text(encoding="utf-8").split("\n")
        for row in _js_symbols(path.read_text(encoding="utf-8")):
            opening = re.sub(r"//[^\n]*$", "", lines[row["start"] - 1]).rstrip()
            if opening.endswith("{") and row["end"] <= row["start"]:
                broken.append((path.name, row))

    assert broken == []


def test_no_definition_inside_a_script_block_is_missing_from_the_map():
    """מונה 2 — תופס את באגים 2 ו-3, על כל התבניות.

    מונה הטווחים לא יכול לתפוס פונקציה שנעלמה, ורשימת שמות ידנית מגנה על
    שלושת המקרים שכבר נמצאו ולא על הבא. זה החסם העליון, באותה תבנית של
    ``id="``.

    הספירה מוגבלת ל**תוך גבולות בלוקי הסקריפט**, וזה נמדד ולא הונח: חסם
    על הקובץ כולו התמלא ברעש שאינו קוד — ``font_preview.html`` מכיל שש
    הגדרות בתוך ``<code>`` ואף ``<script>`` אחד, ו-``compare_paste.html``
    מכיל ``function hello(`` בטקסט הדגמה.
    """
    missing = []
    for path in _templates():
        text = path.read_text(encoding="utf-8")
        lines = text.split("\n")
        symbols = extract_outline(text, str(path))["symbols"]
        known = {row["name"].split(".")[-1] for row in _js_symbols(text)}
        for block in symbols:
            if not block["name"].startswith("script") or block["end"] <= block["start"]:
                continue
            body = "\n".join(lines[block["start"] : block["end"] - 1])
            for found in re.finditer(r"(?:^|[^\w.$])function\s+([A-Za-z_$][\w$]*)\s*\(", body):
                if found.group(1) not in known:
                    missing.append((path.name, found.group(1)))

    assert missing == []


def test_the_three_functions_that_had_vanished_are_back():
    """דרישה **נוספת** על המונה, לא במקומו.

    היא מקבעת בדיוק את המקרים שנמצאו, אבל היא לא הייתה תופסת את הבא
    בתור — לשם כך קיים המונה שמעליה.
    """
    for relative, expected in (
        ("admin_observability.html", {"renderStoryCell", "renderAiExplainCell"}),
        ("md_preview.html", {"executedFunction"}),
    ):
        path = _TEMPLATES / relative
        if not path.exists():  # pragma: no cover
            pytest.skip(f"{relative} לא קיים")

        names = {row["name"] for row in _js_symbols(path.read_text(encoding="utf-8"))}

        assert expected <= names, f"{relative}: חסרות {expected - names}"


# ---------------------------------------------------------------------------
# PR 1.2 — חמשת הממצאים הקריטיים ושתי בעיות האבטחה מסקירת הקוד
#
# כל אחד מהטסטים כאן הורץ על הקוד שלפני התיקון ואומת שהוא נופל שם. טסט
# שנכתב יחד עם תיקון ולא הוכח שהוא מסוגל להיכשל אינו ראיה, הוא קישוט.
#
# ארבעה מחמשת הקריטיים הם אפס מופעים בתבניות של הפרויקט היום — נמדד. הם
# נכנסים בכל זאת כי ``codekeeper_get_repo_file`` משרת כל ריפו ממורר, וכל
# אחת מהצורות האלה היא JavaScript או HTML רגיל לחלוטין.
# ---------------------------------------------------------------------------


def _definitions(text):
    """הגדרות ה-JavaScript שבבלוקי ``<script>``, ותוויות הבלוקים עצמם.

    התחילית נקלפת (``script#x.initColors`` ← ``initColors``) כדי שפונקציה
    בתוך בלוק בעל ``id`` תיכנס ולא תיעלם. הבחירה **מי** נכנס נעשית לפי
    טווח, ראו ``_inside`` — ולא לפי צורת השם.
    """
    return sorted(
        (row["name"].rsplit(".", 1)[-1], row["start"], row["end"])
        for row in _inside(text, "script")
    )


def test_a_line_continuation_inside_a_js_string_does_not_shift_the_lines_after_it():
    """באג 1 מהסקירה, מנגנון א׳ — ``\\`` ואחריו שורה חדשה אמיתית.

    זה המשך שורה חוקי ב-JavaScript. הדילוג על התו שאחרי ``\\`` הזיז את
    האינדקס בשניים ולא ספר את ה-``\\n`` שביניהם, ולכן ``after`` דווח
    בשורה 3 — שורה שאין בה שום פונקציה — במקום 4.
    """
    text = (
        "<script>\n"
        "var s = 'a\\\n"
        "b';\n"
        "function after() {\n"
        "  return 1;\n"
        "}\n"
        "</script>\n"
    )

    assert _definitions(text) == [("after", 4, 6)]


def test_a_signature_spread_over_several_lines_does_not_shift_the_rest_of_the_block():
    """באג 1 מהסקירה, מנגנון ב׳ — ``index = match.end()`` על התאמה רב-שורתית.

    הסגנון שכל פורמטר מייצר כשרשימת הפרמטרים ארוכה. הרג'קס בולע את
    השורות החדשות שבתוך ההתאמה, והמונה לא התקדם — ולכן ``handler`` דווח
    ``2..4``, כלומר נגמר בתוך רשימת הפרמטרים שלו עצמו.

    **הסחף אינו מקומי**, וזה מה שהופך אותו לחמור: גם ``afterwards``,
    שיושב אחריו וכתוב תקין לחלוטין, דווח ``5..7`` במקום ``8..10``.
    """
    text = (
        "<script>\n"
        "const handler = (\n"
        "  a,\n"
        "  b,\n"
        ") => {\n"
        "  a();\n"
        "};\n"
        "function afterwards() {\n"
        "  z();\n"
        "}\n"
        "</script>\n"
    )

    assert _definitions(text) == [("afterwards", 8, 10), ("handler", 2, 7)]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("const f = function (a, o = {}) {\n  z();\n};\n", id="const"),
        pytest.param("var f = function ({x, y}) {\n  z();\n};\n", id="destructured"),
        pytest.param("let f = async function (a = {}) {\n  z();\n};\n", id="async"),
    ],
)
def test_a_default_value_in_an_assigned_function_expression_does_not_close_it_early(source):
    """באג 2 מהסקירה — התיקון של באג "ברירת מחדל סוגרת בחתימה" היה חלקי.

    ``signature`` נקבע מ**צורת הטקסט שהותאם** (``group(0)`` שנגמר ב-``(``),
    והחלופה ``function\\b`` ב-``_JS_ASSIGNED`` אינה בולעת את ה-``(``. לכן
    בצורת ביטוי מוצב התיקון לא חל בכלל, וה-``}`` שסוגר את ברירת המחדל סגר
    את הפונקציה כולה — ``end == start``, בדיוק הפלט שהטסט על צורת ההצהרה
    קיים כדי לחסום.

    המונה "0 מתוך 771" היה ירוק בזכות מזל בקלט: שלושת ביטויי הפונקציה
    המוצבים בתבניות הם ``window.X = function (…)``, צורה שהרג'קס דורש
    לפניה ``const``/``let``/``var`` ולכן אינו מזהה בכלל.
    """
    assert _definitions(f"<script>\n{source}</script>\n") == [("f", 2, 4)]


def test_an_unclosed_jinja_tag_does_not_erase_a_well_formed_one_below_it():
    """באג 3 מהסקירה — ``_skip_past`` גנב את הסוגר של השכנה.

    שגיאת הקלדה אחת, ``{% if broken`` בלי ``%}``, ו-``text.find`` החזיר
    את ה-``%}`` של ``{% block real %}`` שמתחתיה. כל מה שביניהן הפך
    ל"טקסט הארגומנט" של השבורה, ה-``{% endblock %}`` לא מצא למה להתאים,
    והפלט היה ``symbols: []`` — עם ``status: "ok"`` ובלי שום סימן.

    זה המצב שה-docstring של המודול מגדיר כגרוע מכולם: מפה חסרה שנראית
    שלמה.
    """
    text = (
        "before\n"
        "{% if broken\n"
        "some html\n"
        "{% block real %}\n"
        "content\n"
        "{% endblock %}\n"
        "after\n"
    )
    result = _html(text)

    assert result["symbols"] == [{"name": "block real", "start": 4, "end": 6}]


def test_a_truncated_jinja_tag_does_not_produce_a_mangled_name():
    """נלווה לבאג 3 — החיתוך של ``%}`` היה בלתי מותנה.

    הקורא עשה ``text[index + 2 : stop - 2]`` בלי לשאול אם הסוגר נמצא
    בכלל, ולכן ``{% block content`` החזיר ``block conte`` ו-``{% block xy``
    החזיר שם ריק. תגית שלא נסגרה אינה תגית, ולכן היא אינה סימבול.
    """
    assert _html("{% block content")["symbols"] == []
    assert _html("{% block xy")["symbols"] == []


def test_an_unbalanced_paren_in_a_signature_does_not_silence_the_rest_of_the_block():
    """באג 4 מהסקירה — ``signature`` שלא חזר לאפס השתיק את כל מה שאחריו.

    הענף ``if signature: … continue`` לא ניסה להתאים הגדרות חדשות, ולכן
    סוגר עגול אחד שלא נסגר גרם לכל פונקציה שאחריו באותו בלוק לא להיות
    מזוהה בכלל. בלוקי סקריפט כאן מגיעים למאות שורות.

    ההתאוששות אינה "התעלמות מהשגיאה": ``bad`` עצמה עדיין מתקלקלת, כי
    החתימה שלה לא נסגרת. ההבדל הוא שהיא מתקלקלת לבדה.
    """
    text = (
        "<script>\n"
        "function bad(a, (b {\n"
        "  x();\n"
        "}\n"
        "function after() {\n"
        "  y();\n"
        "}\n"
        "</script>\n"
    )
    found = dict((name, (start, end)) for name, start, end in _definitions(text))

    assert found["after"] == (5, 7)


def test_an_id_inside_another_attributes_value_does_not_become_the_anchor():
    """באג 5 מהסקירה, תוצאה א׳ — רג'קס על מחרוזת התכונות הגולמית.

    נמדד ב-Chromium 141.0.7390.37: ``id`` הוא ``real``. הגרסה הקודמת
    החזירה ``div#decoy"`` — שם שכולל מרכאה ו**אינו קיים בקובץ בכלל**.
    """
    assert _html('<div title="x id=decoy" id="real">\n</div>\n')["symbols"] == [
        {"name": "div#real", "start": 1, "end": 2}
    ]
    assert _html('<div data-tpl="<span id=inner>" id="real">\n</div>\n')["symbols"] == [
        {"name": "div#real", "start": 1, "end": 2}
    ]


def test_a_type_inside_another_attributes_value_does_not_hide_the_scripts_functions():
    """באג 5 מהסקירה, תוצאה ב׳ — וזו החמורה מהשתיים.

    ``type=`` שיושב בתוך ערך של תכונה אחרת גרם ל-``_is_javascript``
    להחזיר ``False``, ואז הבלוק דווח כגבול בלבד ו**כל הפונקציות שבתוכו
    נעלמו**. נמדד ב-Chromium: הבלוק הזה **רץ** כ-JavaScript.
    """
    text = (
        '<script data-note="see type=text/plain">\n'
        "function reallyReal() {\n"
        "  z();\n"
        "}\n"
        "</script>\n"
    )

    assert _definitions(text) == [("reallyReal", 2, 4)]


def test_an_unquoted_attribute_value_ending_in_a_slash_is_not_self_closing():
    """WARN-004 מהסקירה — הלוכסן שייך לערך, לא לתגית.

    נמדד ב-Chromium 141.0.7390.37: ``<a id="k" href=/>text</a>`` נותן
    ``href="/"`` ואת הטקסט **בתוך** ה-``<a>``. לפי הטוקנייזר של WHATWG
    ערך לא מצוטט נגמר ברווח או ב-``>`` בלבד. הגרסה הקודמת בדקה
    ``endswith("/")`` על המחרוזת הגולמית, ולכן החזירה ``1..1`` ולא דחפה
    את התגית למחסנית — כך שה-``</a>`` שאחריה גם לא מצא התאמה.

    המקרה השני הוא ההגנה מפני תיקון-יתר: ``/>`` על אלמנט ב-SVG **כן**
    סוגר את עצמו, ושם ההתנהגות הקיימת נכונה.
    """
    assert _html('<a id="k" href=/>\ntext\n</a>\n')["symbols"] == [
        {"name": "a#k", "start": 1, "end": 3}
    ]
    assert _html('<svg>\n<path id="p" d="M0 0" />\n</svg>\n')["symbols"] == [
        {"name": "path#p", "start": 2, "end": 2}
    ]


def test_a_run_of_whitespace_after_the_function_keyword_stays_linear():
    """SEC-001 מהסקירה — backtracking ריבועי ב-``_JS_FUNCTION``.

    ``\\s*\\*?\\s*`` הם שני ``\\s*`` צמודים שמופרדים באטום אופציונלי: על
    רצף רווחים באורך *m* יש O(m) דרכים לפצל אותו, וכל פיצול נבדק מחדש מול
    ``[A-Za-z_$]`` שנכשל. נמדד על הקוד הישן: 0.63 שניות ל-10KB, 2.53
    ל-20KB, 9.98 ל-40KB — פי ארבע לכל הכפלה, כלומר סדר גודל של שבוע
    בתקרת ה-10MB שהכלי מתיר.

    התקציב כאן רחב פי מאות ממה שהתיקון צריך (נמדד: 0.01 שניות) ופי מאות
    פחות ממה שהבאג נותן, כדי שהטסט לא יהיה שביר על מכונה עמוסה.
    """
    text = "<script>\nfunction" + " " * 40_000 + "\n</script>\n"

    started = time.perf_counter()
    _html(text)
    elapsed = time.perf_counter() - started

    assert elapsed < 1.0, f"{elapsed:.2f} שניות — הריבועיות חזרה"


def test_deeply_nested_template_literals_do_not_raise_from_our_side():
    """SEC-002 מהסקירה — רקורסיה בלי חסם ב-``_skip_string``.

    כל מחרוזת שנפתחת בתוך ``${…}`` נכנסה למסגרת חדשה, שלושה בתים לרמה,
    ולכן קובץ של כ-3KB הפיל ``RecursionError`` שאיש לא תפס לאורך המסלול
    עד לקוח ה-MCP. זה סתר את מה שהמודול מצהיר על עצמו — שערוץ הכשל הוא
    ערך ההחזרה ולא חריגה — ואת ``test_deep_nesting_does_not_raise_from_our_side``
    שהפרויקט כבר קיבע לסורק הפייתון.

    999 רמות אינן מספר שרירותי: הן מעל מגבלת הרקורסיה של CPython, שהיא
    1000 כברירת מחדל. הטסט מאמת את המגבלה כדי שלא יאבד את מה שהוא בודק.
    """
    assert sys.getrecursionlimit() <= 1000, "מגבלת הרקורסיה הועלתה — הטסט איבד את מה שהוא בודק"

    result = _html("<script>\n" + "`${" * 999 + "\n</script>\n")

    assert result["status"] == "ok"


def test_every_definition_is_reported_on_a_line_that_actually_contains_its_name():
    """המונה הרביעי — אורקל שנגזר מהטקסט, לא מהמימוש, על כל התבניות.

    הטענה היא הדבר הפשוט ביותר שכל הפיצ'ר מבטיח: ``start`` שחוזר למפה
    הוא שורה שאפשר להזין ל-``lines=``, ולכן השם שדווח חייב להיות כתוב
    בה. שלושת המונים שמעליו עיוורים לזה — מונה הטווח בודק רק שורות
    שנגמרות ב-``{``, וחתימה רב-שורתית נגמרת ב-``(``; ומונה ההגדרות
    החסרות סופר **כמה** נמצאו ולא **איפה**.

    **מה שהמונה הזה אינו: ראיה לתיקון של באג 1.** הרצתי אותו על הקוד
    שלפני התיקון והוא **עבר**. זה לא פגם בו אלא עובדה על הקורפוס, והיא
    נמדדה: אין בכל 66 התבניות אף חתימה רב-שורתית ואף ``\\`` שאחריו שורה
    חדשה, ולכן הפלט של הישן והחדש על כל הקורפוס זהה — 2,125 סימבולים,
    אפס הבדלים. שום מונה ברמת הקורפוס אינו יכול להבדיל ביניהם. מה שכן
    מוכיח את התיקון הם שני הטסטים המכוונים שלמעלה, ושניהם נופלים על
    הקוד הישן.

    התפקיד שלו הוא קדימה: התבנית הראשונה שתיכתב בסגנון שמייצר את הצורה
    הזאת, או שינוי עתידי בסורק שיחזיר את הסחף, נתפסים כאן.
    """
    misplaced = []
    for path in _templates():
        text = path.read_text(encoding="utf-8")
        lines = text.split("\n")
        for name, start, _ in _definitions(text):
            if name not in lines[start - 1]:
                misplaced.append((path.name, name, start, lines[start - 1].strip()[:60]))

    assert misplaced == []


def test_a_jinja_block_closed_over_by_an_ancestor_is_reported_and_not_dropped():
    """סימבול שנמחק בשקט — אותה מחלקת כשל, בפונקציה האחות.

    ``{% block x %}`` שנפתח בתוך ``{% if %}`` ולא נסגר לפני ה-``{% endif %}``
    נעלם מהמפה לגמרי: ה-``endif`` שלף את ה-``if`` ומחק איתו את כל מה
    שהיה מעליו במחסנית, בלי לדווח. ``_close_tag`` עושה את זה נכון
    למחסנית ה-HTML מהיום הראשון — הוא מדווח את מי שהיה פתוח בפנים עד
    שורת הסגירה — ובמחסנית ה-Jinja זה פשוט היה חסר.

    זה גם סתר את ``docs/mcp-server-retrieval.rst``, שמבטיח שתגית שלא נסגרה מדווחת
    עד סוף הקובץ. הבטחה שמתקיימת כשאין ``{% endif %}`` כלל, ולא התקיימה
    כשיש.

    נמדד: בכל התבניות של הפרויקט ``block`` ו-``endblock`` מאוזנים, ולכן
    זה אינו ניתן להגעה כאן היום.
    """
    text = "{% if a %}\n{% block x %}\ntext\n{% endif %}\n"

    assert _html(text)["symbols"] == [{"name": "block x", "start": 2, "end": 4}]

    # בקרה: בלי ``{% endif %}`` בכלל, הדיווח עד סוף הקובץ עבד גם קודם.
    assert _html("{% if a %}\n{% block x %}\ntext\n")["symbols"] == [
        {"name": "block x", "start": 2, "end": 4}
    ]


# ---------------------------------------------------------------------------
# שני ממצאי הריוויו על PR 1.2
#
# שניהם פרה-קיימים — הם היו שבורים גם לפני PR 1.2 — ושניהם אפס מופעים
# בתבניות של הפרויקט. הם נכנסים כי הכלי משרת כל ריפו ממורר, וגם כי השני
# הוא חור בהגנה ולא באג בפלט.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param("function foo()\n{\n  z();\n}\n", ("foo", 2, 5), id="declaration"),
        pytest.param(
            "const foo = function ()\n{\n  z();\n};\n", ("foo", 2, 5), id="expression"
        ),
        pytest.param("const foo = (a) =>\n{\n  z();\n};\n", ("foo", 2, 5), id="arrow"),
        pytest.param(
            "function foo()\n// why\n{\n  z();\n}\n", ("foo", 2, 6), id="line-comment"
        ),
        pytest.param(
            "const foo = (a) =>\n/* why */\n{\n  z();\n};\n",
            ("foo", 2, 6),
            id="block-comment",
        ),
    ],
)
def test_a_body_brace_on_its_own_line_does_not_close_the_function_at_its_signature(
    body, expected
):
    """סגנון Allman — ``{`` בשורה נפרדת — החזיר ``end == start``.

    הענף שסוגר פונקציה בסוף שורה קיים בשביל חץ בלי גוף מסולסל
    (``const f = x => x + 1``), שאין דבר אחר שיסגור אותו. הוא לא הבחין בין
    "אין גוף מסולסל" לבין "הגוף מתחיל בשורה הבאה", ולכן שלוש הצורות —
    הצהרה, ביטוי מוצב וחץ — חזרו כטווח באורך שורה אחת על פונקציה שלמה.

    **הכלל אומת ב-Node 22.22.2 דרך ``new Function``, ולא נכתב מהזיכרון:**
    ``function`` בכל צורותיו הוא ``SyntaxError`` בלי גוף בסוגריים
    מסולסלים, ולכן צורה כזאת חייבת להמתין תמיד. רק חץ יכול בלי סוגריים.

    **שני מקרי ההערה אינם קישוט.** באותה הרצה נמדד ש-
    ``function foo()\\n// why\\n{\\n}`` הוא JavaScript **תקין**. ההצעה
    המקורית — "אל תסגור אם התו הלא-רווח הבא הוא ``{``" — נכשלת עליו, כי
    התו הבא הוא ``/``. לכן הקורא-קדימה מדלג גם הערות.
    """
    found = _definitions(f"<script>\n{body}</script>\n")

    assert found == [expected]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param("const f = x => x + 1;\n", ("f", 2, 2), id="expression-body"),
        pytest.param("const f = (a, b = (1)) => a;\n", ("f", 2, 2), id="nested-parens"),
        pytest.param("const f = a => foo(\n  1);\n", ("f", 2, 3), id="wrapped-call"),
        pytest.param("function f() {\n  z();\n}\n", ("f", 2, 4), id="k-and-r"),
    ],
)
def test_the_forms_that_do_end_on_their_line_still_do(body, expected):
    """בקרה על תיקון-יתר, וזה הסיכון האמיתי של השינוי הזה.

    חץ עם גוף ביטוי **חייב** להמשיך להיסגר בסוף השורה — אין לו ``{``
    שיסגור אותו, ומימוש שיפסיק לסגור אותו יגרור אותו עד סוף הבלוק.

    ``wrapped-call`` הוא המקרה שמראה למה מבחן הסוגריים העגולים עדיין
    נחוץ לצד הדגל החדש: ``const f = a => foo(`` שנמשך לשורה הבאה הוא גוף
    ביטוי שטרם נגמר, והסוגר הפתוח הוא מה שמונע סגירה מוקדמת.
    """
    found = _definitions(f"<script>\n{body}</script>\n")

    assert found == [expected]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "const f = (a) =>\n  a + 1;\n", ("f", 2, 3), id="body-on-the-next-line"
        ),
        pytest.param(
            "const f = a =>\n  a + 1;\n", ("f", 2, 3), id="no-parens-body-next-line"
        ),
        pytest.param(
            "const f = (a) =>\n  a +\n  1;\n", ("f", 2, 4), id="body-over-three-lines"
        ),
        pytest.param(
            "const f = a =>\n  // why\n  a + 1;\n", ("f", 2, 4), id="comment-before-body"
        ),
        pytest.param(
            "const f = a => a ? 1 :\n  2;\n", ("f", 2, 3), id="ternary-broken-at-colon"
        ),
    ],
)
def test_a_brace_less_arrow_body_that_starts_on_the_next_line_is_not_closed_early(
    body, expected
):
    """גוף ביטוי שמתחיל בשורה שאחרי ה-``=>``, ושנמשך על כמה שורות.

    זו אותה מחלקה בדיוק שסגנון Allman היה בה: הענף שסוגר חץ בגבול שורה
    לא הבחין בין "אין גוף" לבין "הגוף מתחיל בשורה הבאה", ולכן החזיר
    ``end == start`` על פונקציה שלמה.

    **שתי עובדות דקדוק, ושתיהן נמדדו ב-Node 22.22.2 דרך ``new Function``
    ולא נכתבו מהזיכרון.** הראשונה: גוף חץ **אינו יכול להיות ריק** —
    ``const f = (a) =>`` ואז ``;`` הוא ``SyntaxError``, ולכן ירידת השורה
    שצמודה ל-``=>`` לעולם אינה מסיימת את הגוף. השנייה, בשאלה דקדוקית
    טהורה שאין בה תלות ב-ASI: ``(a +)`` הוא שגיאת תחביר בזמן ש-``(a + b)``
    תקין, כלומר שורה שנגמרת ב-``+`` משאירה את הביטוי חסר. אותה מדידה
    דחתה את ``! ~ { ; ) ]`` ואת מזהים וספרות, ואישרה את ``:`` בהקשר של
    תלתן — ``a ? 1 :`` ואז ``2`` בשורה הבאה הוא קוד תקין.

    ``comment-before-body`` הוא הסיבה שהמבחן "הגוף התחיל" עובר דרך
    קורא שמדלג הערות ולא דרך "התו הלא-רווח הבא".
    """
    found = _definitions(f"<script>\n{body}</script>\n")

    assert found == [expected]


def test_the_templates_are_found_from_any_working_directory(monkeypatch, tmp_path):
    """החור בהגנה עצמה, ולא באג בפלט — ולכן הוא החמור מהשניים.

    ``_TEMPLATES`` היה נתיב **יחסי**, ולכן הרצה מספרייה אחרת לא נכשלה אלא
    **דילגה**. נמדד: 124 עוברים ו-17 מדולגים במקום 141, והחבילה דיווחה
    ירוק. בין המדולגים היו שלושת המונים שרצים על כל התבניות — כלומר כל
    ההגנה שנבנתה על באגי הסורק נעלמה בשקט, ומי שהסתכל על הפלט ראה ירוק.

    זה אותו דפוס שנתפס כאן כבר פעמיים: מונה שרץ על קובץ אחד במקום על כל
    הקורפוס, ובדיקה שהתקיימה על מחרוזת ולא על האלמנט. **ירוק שאינו אומר
    את מה שנראה שהוא אומר.**

    הטענה היא על ``_TEMPLATES`` **ישירות** ולא דרך ``_templates()``, וזה
    מכוון: על הקוד שלפני התיקון ``_templates()`` היה עושה ``skip`` אחרי
    ה-``chdir``, והטסט הזה היה מדולג במקום ליפול — כלומר חוזר בדיוק על
    הדפוס שהוא קיים כדי לתפוס.
    """
    expected = _templates()
    assert expected, "לא נמצאו תבניות בכלל — הטסט איבד את מה שהוא בודק"

    monkeypatch.chdir(tmp_path)

    assert sorted(_TEMPLATES.rglob("*.html")) == expected
    assert _templates() == expected


# ---------------------------------------------------------------------------
# CSS — הסימבול הוא בלוק הסלקטור, והעיקר הוא ה-at-rules
#
# שלושת המונים למטה רצים על **כל** קובצי ה-CSS בריפו ולא על אחד מהם. זה
# החור שנתן לבאגים של HTML לשרוד: מונה תקין שרץ על קובץ אחד שיצא מאוזן
# במקרה היה ירוק בזמן שהבאג ישב בקבצים אחרים.
# ---------------------------------------------------------------------------

_CSS_ROOTS = (_REPO_ROOT / "webapp", _REPO_ROOT / "docs")


def _css(text, **kw):
    return extract_outline(text, "styles.css", **kw)


def _css_files():
    """כל קובצי ה-CSS בריפו. **תיקייה שקיימת וריקה היא כישלון, לא דילוג.**

    **והבדיקה היא לכל שורש בנפרד ולא על האיחוד**, כי איחוד לא-ריק אינו
    אומר שכל שורש תרם. ``webapp/`` לבדו מספיק להשאיר את האיחוד לא-ריק,
    ואז ``docs/`` יכול להתרוקן והמונים יסרקו פחות בלי שאף טסט יראה —
    בדיוק סוג הירוק שאינו אומר את מה שנראה שהוא אומר.
    """
    missing = [root for root in _CSS_ROOTS if not root.is_dir()]
    if missing:  # pragma: no cover - הריפו תמיד מכיל אותן
        pytest.skip(f"{missing} אינן קיימות")

    found = []
    for root in _CSS_ROOTS:
        here = sorted(
            path for path in root.rglob("*.css") if "node_modules" not in path.parts
        )

        assert here, f"{root} קיימת אך אין בה CSS"

        found += here

    return sorted(found)


def _base_template():
    """``base.html`` ואת המפה שלה — התבנית שכל עמוד בוובאפ יורש ממנה, ולכן
    יושבים בה יחד תגיות ג'ינג'ה, עוגני HTML, CSS ו-JavaScript.

    **נקובה בשם, ובלי דילוג.** עד הסרת ה-Onboarding (2026-10-18) היא נגזרה
    כ"התבנית עם הכי הרבה סימבולים", וזו הייתה ``base.html``. ההסרה הקטינה
    אותה, והמקסימום עבר בשקט ל-``md_preview.html`` — שבה ``#`` הוא בעיקר
    סלקטורי CSS, ו-``"block "`` תופס גם את ``#md-content .code-block pre``.
    כלומר הבחירה לפי גודל החליפה את הנושא של הטסט, והטענות שנמדדו על
    ``base.html`` נבדקו פתאום על קובץ אחר. החשש שהגזירה נועדה לפתור — שם
    קובץ שמשתנה, וטסט שמדלג בהיעדרו ונשאר ירוק — אינו קיים כאן: אין דילוג,
    ותבנית חסרה מפילה את הטסט ב-``FileNotFoundError``.
    """
    path = _TEMPLATES / "base.html"
    return path, extract_outline(path.read_text(encoding="utf-8"), path.name)


def _densest_css_file():
    """הקובץ עם הכי הרבה סימבולים מבין קובצי ה-CSS, ואת השם הארוך בו.

    **נגזר מהקורפוס ולא נקוב בשם.** שלושת הטסטים שנשענים על "הקובץ
    הגדול" נקבו קודם ב-``repo-browser.css`` ודילגו בהיעדרו — כלומר
    שינוי שם היה הופך אותם ל**ירוקים** בזמן שהם מפסיקים לבדוק. והם
    הראיה היחידה לעימוד ולמרווח מול תקציב הבתים.

    הקובץ אכן נמדד כמקסימום בקורפוס, ולכן הגזירה אינה מרחיבה ואינה
    מצמצמת — היא רק מפסיקה להיות תלויה בשם. **חוץ מקובץ ממוזער**
    (``font-awesome.min.css``, ``home_notes.bundle.css``): הכול בו בשורה אחת,
    ואין בו טווחים לבדוק. באנדל הוא עותק שנבנה מקבצים אחרים שבקורפוס.
    """
    found = max(
        ((path, _css(path.read_text(encoding="utf-8"))) for path in _css_files() if not path.name.endswith((".min.css", ".bundle.css"))),
        key=lambda pair: len(pair[1]["symbols"]),
    )
    return found[0], found[1]


#: ``@keyframes``, עם תחילית ספק או בלעדיה. **עוגן ותחילית אופציונלית
#: ולא ``in``**: ההבחנה הזאת נמדדה ב-CSSOM — ``@-webkit-keyframes`` ממופה
#: לאותו ``CSSKeyframesRule`` וילדיו הם צעדים, בדיוק כמו הצורה ללא
#: תחילית. בדיקת הכלה הייתה מסכימה עם הסורק רק כל עוד אין בקורפוס אף
#: צורה עם תחילית — נמדד שאין, וזה בדיוק ירוק שלא אומר את מה שנראה שהוא
#: אומר. הסורק כן מדלג על שתיהן, ולכן המונה חייב להכיר את שתיהן.
_KEYFRAMES_PRELUDE = re.compile(r"@(?:-[A-Za-z]+-)?keyframes\b", re.IGNORECASE)

#: רצף רווחים, לזיהוי prelude שכולו רווחים — כלומר בלוק בלי שם.
_WHITESPACE_RUN = re.compile(r"\s+")


def _keyframe_steps(blocks):
    """מספר הבלוקים ב-``blocks`` שהם צעד בתוך ``@keyframes``.

    צעד אינו סימבול — ``0%`` ו-``to`` הם רעש ולא ניווט — ולכן הוא נספר
    בנפרד וההשוואה היא ``סימבולים + צעדים == בלוקים``.
    """
    return sum(1 for _, parent in blocks if _KEYFRAMES_PRELUDE.match(parent.strip()))


def _nameless_blocks(blocks):
    """מספר הבלוקים ב-``blocks`` שאין להם prelude בכלל.

    **בלוק בלי שם אינו סימבול**, ויש לזה כלל מוצהר וטסט משלו: שם ריק
    אינו מזהה, ``symbol=`` לא ימצא אותו, והוא תופס מקום בעמוד בלי לומר
    דבר. האורקל סופר סוגריים מבניים ולכן הוא **כן** רואה אותו, ולכן
    ההחסרה כאן — בדיוק כמו צעדי ``@keyframes``.

    בקורפוס זה אינו מקרה תיאורטי: ``base.html`` מכיל שתי הערות Jinja
    בתוך בלוקי ``<style>``, וכל אחת מהן היא ``{`` שנסגר ב-``#}`` —
    כלומר בלוק מאוזן בלי prelude. זה גם מה שמאפשר להשמיט את ``{#``
    מרשימת פותחי ה-Jinja: הערה נעלמת מעצמה, בלי טיפול מיוחד.
    """
    return sum(1 for prelude, _ in blocks if not _WHITESPACE_RUN.sub(" ", prelude).strip())


def _structural_blocks(text):
    """כל בלוק ב-CSS, כ-``(prelude, prelude_של_ההורה)``.

    **נכתב כאן ולא נקרא מהמימוש, וזו כל הנקודה.** מונה שגוזר את הציפייה
    מאותו מקור שהוא בודק הוא טאוטולוגי: קריסה חלקית עוברת אותו. הלולאה
    כאן מכירה את אותם מצבים — הערה, מחרוזת, ``url()``, Jinja — אבל היא
    כתובה בנפרד, ולכן היא ראיה ולא הד.

    .. warning::

       **אל תייבא מכאן שום דבר מ-``css.py``, גם לא רשימת קבועים.**
       השכפול כאן הוא ההגנה, לא חוב: ברגע שהאורקל מייבא את
       ``_JINJA_OPENERS`` או קורא ל-``_skip_url``, שני צידי ההשוואה
       יוצאים ממקור אחד — ואז באג באותו קבוע עובר את המונה בשקט, כי
       גם הציפייה וגם הנבדק מכילים אותו. זו בדיוק השורה שמישהו ימחק
       "כדי להימנע משכפול", ולכן היא כתובה.

       מה שכן נדרש כשהמימוש משתנה: לעדכן את הכלל **גם כאן, ידנית**,
       ולוודא שהעדכון נובע מהתנהגות מדודה (מה שהדפדפן עושה) ולא
       מהעתקה של הקוד החדש.
    """
    blocks = []
    stack = []
    index, size = 0, len(text)
    piece_from = 0

    def prelude():
        raw = text[piece_from:index]
        # הערות ומבני Jinja **אינם** חלק מהשם. ההערה כבר הייתה כאן;
        # ה-Jinja נוסף כי בלעדיו בלוק שכל ה-prelude שלו ``{{ sel }}``
        # נראה כאן כבעל שם בזמן שהמימוש מייצר לו שם ריק ומשמיט אותו —
        # והמונה היה מדווח את ההשמטה הנכונה כשגיאה של עצמו.
        raw = re.sub(r"/\*.*?\*/", " ", raw, flags=re.S)
        return re.sub(r"\{%.*?%\}|\{\{.*?\}\}", " ", raw, flags=re.S)

    while index < size:
        char = text[index]
        if text.startswith("/*", index):
            found = text.find("*/", index + 2)
            index = size if found < 0 else found + 2
            continue
        # ``{#`` **אינו** פותח כאן, כמו במימוש ומאותו נימוק מדוד:
        # ב-CSS ממוזער ``{#`` הוא סוגר-בלוק-פותח ואחריו סלקטור id, וב-
        # Chromium ``@media print{#a{...}}`` נותן שני כללים. הערת Jinja
        # ממשיכה להיעלם מעצמה, כי ``{#...#}`` מאוזן בסוגריים והבלוק
        # שנוצר הוא בלי שם.
        opener = next(
            (pair for pair in (("{%", "%}"), ("{{", "}}"))
             if text.startswith(pair[0], index)),
            None,
        )
        if opener:
            found = text.find(opener[1], index + 2)
            index = size if found < 0 else found + len(opener[1])
            continue
        if char in "\"'":
            quote = char
            index += 1
            while index < size and text[index] != quote:
                index += 2 if text[index] == "\\" else 1
            index += 1
            continue
        if text[index : index + 4].casefold() == "url(":
            # גוף ``url()`` יכול להכיל ביטוי Jinja, ואז ה-``)`` הראשון
            # סוגר את הביטוי ולא את ``url``. אותו כלל כמו במימוש,
            # ובלולאה נפרדת.
            index += 4
            while index < size:
                if text.startswith("{{", index) or text.startswith("{%", index):
                    closer = "}}" if text[index + 1] == "{" else "%}"
                    found = text.find(closer, index + 2)
                    index = size if found < 0 else found + 2
                    continue
                if text[index] == ")":
                    index += 1
                    break
                index += 1
            continue
        if char == "{":
            here = prelude()
            blocks.append((here, stack[-1] if stack else ""))
            stack.append(here)
            index += 1
            piece_from = index
            continue
        if char == "}":
            if stack:
                stack.pop()
            index += 1
            piece_from = index
            continue
        if char == ";":
            index += 1
            piece_from = index
            continue
        index += 1
    return blocks


def test_the_css_symbol_count_equals_the_braces_that_are_really_structural():
    """מונה בלתי-תלוי, על כל קובצי ה-CSS: כל ``{`` הוא בלוק אחד בדיוק.

    השוויון מדויק ולא חסם, כי בקורפוס הזה אין ``{`` שאינו פותח בלוק —
    נמדד. **ושני סוגי בלוק אינם סימבולים ולכן נספרים בנפרד:** צעד בתוך
    ``@keyframes`` (54 בקורפוס) ובלוק בלי prelude. שניהם כלל מוצהר
    במימוש עם טסט משלו, והאורקל סופר סוגריים מבניים ולכן הוא רואה את
    שניהם — הסכום הוא זה שחייב לצאת שווה.
    """
    for path in _css_files():
        text = path.read_text(encoding="utf-8")
        blocks = _structural_blocks(text)
        steps = _keyframe_steps(blocks)
        nameless = _nameless_blocks(blocks)
        symbols = _css(text)["symbols"]

        assert len(symbols) + steps + nameless == len(blocks), (
            f"{path.name}: {len(symbols)} סימבולים + {steps} צעדים "
            f"+ {nameless} בלי שם מול {len(blocks)} בלוקים מבניים"
        )


def test_every_css_block_range_is_balanced_in_braces():
    """מונה מבני, על כל קובצי ה-CSS: הטווח שדווח הוא בלוק שלם.

    נגזר מהטקסט ולא מהמימוש, ולכן אינו יכול "להסכים" עם באג: ``end``
    שמצביע שורה אחת מוקדם מדי משאיר ``{`` בלי ``}``.
    """
    broken = []
    for path in _css_files():
        text = path.read_text(encoding="utf-8")
        lines = text.split("\n")
        for row in _css(text)["symbols"]:
            body = "\n".join(lines[row["start"] - 1 : row["end"]])
            body = re.sub(r"/\*.*?\*/", " ", body, flags=re.S)
            if body.count("{") != body.count("}"):
                broken.append((path.name, row["name"][:40], row["start"], row["end"]))

    assert broken == []


def test_every_css_symbol_starts_on_a_line_that_carries_its_selector():
    """אורקל השורה, על כל קובצי ה-CSS.

    ``start`` שחוזר למפה הוא שורה שאפשר להזין ל-``lines=``, ולכן תחילת
    הסלקטור חייבת להיות כתובה בה. הטענה היא על ה**התחלה** של השם ולא על
    כולו, כי סלקטור שפרוס על כמה שורות מנורמל לשם אחד — ובקורפוס הזה יש
    448 כאלה.
    """
    misplaced = []
    for path in _css_files():
        text = path.read_text(encoding="utf-8")
        lines = text.split("\n")
        for row in _css(text)["symbols"]:
            head = row["name"].split(",")[0].split(" ")[0]
            if head and head not in lines[row["start"] - 1]:
                misplaced.append(
                    (path.name, row["name"][:40], row["start"], lines[row["start"] - 1][:50])
                )

    assert misplaced == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            "/* .fake { } */\n.real {\n  color: red;\n}\n",
            [(".real", 2, 4)],
            id="brace-in-comment",
        ),
        pytest.param(
            '.real {\n  content: "{";\n}\n',
            [(".real", 1, 3)],
            id="brace-in-string",
        ),
        pytest.param(
            ".real {\n  background: url('a{b}c.png');\n}\n",
            [(".real", 1, 3)],
            id="brace-in-quoted-url",
        ),
        pytest.param(
            ".real {\n  background: url(a{b}c.png);\n}\n",
            [(".real", 1, 3)],
            id="brace-in-bare-url",
        ),
        pytest.param(
            ".real {\n  background: url('data:image/svg+xml;utf8, <svg/>');\n}\n",
            [(".real", 1, 3)],
            id="semicolon-in-url",
        ),
        pytest.param(
            "@import url(other.css);\n@charset \"utf-8\";\n.real {\n  color: red;\n}\n",
            [(".real", 3, 5)],
            id="at-rule-without-a-block",
        ),
        pytest.param(
            "{% if dark %}\n.real {\n  color: {{ shade }};\n}\n{% endif %}\n",
            [(".real", 2, 4)],
            id="jinja-inside-css",
        ),
        pytest.param(
            ".real {\n  background: URL(a{b}c.png);\n}\n",
            [(".real", 1, 3)],
            id="url-in-upper-case",
        ),
        pytest.param(
            ".real {\n  background: image-set(url(a{b}c.png));\n}\n",
            [(".real", 1, 3)],
            id="url-nested-in-another-function",
        ),
        pytest.param(
            ".real {\n  --x: nourl(;\n}\n.after {\n  color: red;\n}\n",
            [(".real", 1, 3), (".after", 4, 6)],
            id="a-name-that-ends-in-url",
        ),
        pytest.param(
            "@media print{#a{color:red}}\n.b{color:blue}\n",
            [("#a", 1, 1), ("@media print", 1, 1), (".b", 2, 2)],
            id="an-id-selector-right-after-a-brace",
        ),
        pytest.param(
            '.x{content:"#}"}#a{color:red}\n',
            [("#a", 1, 1), (".x", 1, 1)],
            id="a-jinja-comment-closer-inside-a-string",
        ),
        pytest.param(
            "{# note #}\n.a{color:red}\n",
            [(".a", 2, 2)],
            id="a-jinja-comment-is-still-not-a-symbol",
        ),
        pytest.param(
            ".hero {\n"
            "  background: url({{ url_for('static', filename='a.png') }});\n"
            "  color: red;\n"
            "}\n"
            ".after { color: blue }\n",
            [(".hero", 1, 4), (".after", 5, 5)],
            id="url-holding-a-jinja-expression",
        ),
    ],
)
def test_a_brace_that_is_not_structural_does_not_open_a_block(text, expected):
    """כל מצב בלקסר, ומקרה אחד שמוכיח אותו.

    שלושה מהמצבים האלה **קיימים בקורפוס** ואינם סינתטיים: סוגריים
    מסולסלים בתוך הערה שמצטטת CSS (חמישה מופעים, ב-``note-boards.css``,
    ``split-view.css`` ו-``sticky-notes.css``), ``;`` בתוך ``url()``
    מצוטט (``nano.min.css``), ו-Jinja בתוך ``<style>`` (שמונה מ-48
    הבלוקים בתבניות).

    **ושלושת המקרים של ``url`` אינם קוסמטיקה.** אי-תלות ברישיות היא
    תכונה של השפה: שמות פונקציות ב-CSS אינם תלויי רישיות, ובקורפוס יש
    18 מופעים של ``URL(`` — כולם JavaScript (``URL.createObjectURL``)
    שסורק ה-CSS אינו רואה, וזו בדיוק הסיבה שהמקרה נבדק כאן ולא נשען על
    הקורפוס. ושמונה מופעים של ``url(`` שקודמת לו אות הם מאותה משפחה,
    ולכן שם שנגמר ב-``url`` אינו פותח דילוג.
    """
    names = [(row["name"], row["start"], row["end"]) for row in _css(text)["symbols"]]

    assert names == expected


@pytest.mark.parametrize(
    ("broken", "residue"),
    [("{% if x", "if x "), ("{{ x", "x ")],
    ids=["jinja-tag", "jinja-expression"],
)
def test_an_unclosed_jinja_construct_does_not_erase_the_blocks_below_it(broken, residue):
    """מבנה Jinja בלי סוגר בולע שני תווים, לא את שאר הקובץ.

    זו אותה החלטה שכבר נלקחה ב-``_jinja_tag_end`` בסורק ה-HTML ומאותה
    סיבה: חיפוש סוגר בלי גבול מחזיר את המופע הבא איפשהו בקובץ, ולכן
    מבנה שבור אחד מוחק מהמפה קוד תקין לגמרי — עם ``status: "ok"`` ובלי
    שום סימן שמשהו חסר.

    **השארית בשם מוצהרת ואינה נעלמת.** ``.a`` מקבל כאן שם עם קידומת
    (``if x .a``) ושורת פתיחה מוקדמת באחת, כי מה שנשאר מהתגית השבורה
    נאסף כ-prelude. זה מכוון: כל חלופה שמנקה את השם דורשת ניחוש איפה
    התגית הייתה נגמרת, ואין לזה בסיס. ונמדד ב-Chromium 141 שהקלט הזה
    כקובץ CSS מייצר **אפס כללים** — כלומר הסורק כאן נדיב מהדפדפן ולא
    קמצן ממנו, וזו הסיבה שהשארית קוסמטית והבליעה לא הייתה.
    """
    text = f"{broken}\n.a{{color:red}}\n.b{{color:blue}}\n"

    names = [(row["name"], row["start"], row["end"]) for row in _css(text)["symbols"]]

    assert names == [(f"{residue}.a", 1, 2), (".b", 3, 3)]


# ---------------------------------------------------------------------------
# ``symbol=`` על שמות שאינם פייתון
#
# הפילטר עובד על כל שם שהמפה מחזירה, לא רק על המנוקדים — אבל עד כאן לא
# היה מי שמחזיק את זה: כל טסטי ה-``symbol=`` היו על שמות פייתון, בזמן
# שארבעה docstrings כבר מזכירים אותו בהקשר CSS ו-HTML. הבטחה לצרכן בלי
# טסט היא הבטחה שאף אחד אינו אוכף.
# ---------------------------------------------------------------------------


def test_symbol_narrows_a_css_file_to_its_at_rules():
    """``symbol="@media"`` הוא הדרך למצוא את המובייל וה-RTL בקובץ גדול.

    זה מה שהופך את המפה לשימושית על קובץ שיש בו מאות בלוקים: נמדד
    שהקובץ הצפוף בקורפוס מחזיר 486 סימבולים בחמישה עמודים, ורק שש
    שאילתות מדיה — כלומר עמוד אחד, עם הטווחים שאפשר להמשיך מהם ישר
    ל-``lines=``.

    **הטענה היא שהסינון מצמצם, ולא שמוחזרות שורות.** טסט שבודק
    אי-ריקנות לבדה עובר גם על סינון שאינו מסנן כלום — וזה בדיוק סוג
    הירוק שאינו אומר את מה שנראה שהוא אומר.
    """
    path, mapped = _densest_css_file()
    text = path.read_text(encoding="utf-8")

    found = extract_outline(text, path.name, symbol="@media")

    assert found["total"] < mapped["total"] / 10, (
        f"{path.name}: הסינון החזיר {found['total']} מתוך {mapped['total']} — "
        "זה אינו צמצום"
    )
    assert found["total"] > 0
    for row in found["symbols"]:
        assert row["name"].startswith("@media"), row["name"]
        assert row["end"] > row["start"], f"{row['name']} בלי טווח"


@pytest.mark.parametrize(
    ("probe", "prefixed", "note"),
    [
        pytest.param("#", False, "עוגני HTML וסלקטורי id יחד", id="a-hash"),
        pytest.param("block ", True, "תגיות ג'ינג'ה בלבד", id="a-jinja-block"),
    ],
)
def test_symbol_narrows_a_template_to_the_names_that_carry_the_term(probe, prefixed, note):
    """באותה תבנית יושבים סימבולים משלוש שפות, ו-``symbol=`` חותך ביניהם.

    תבנית מחזיקה תגיות ג'ינג'ה, אלמנטים עם עוגן, סלקטורי CSS מתוך
    ``<style>`` והגדרות JavaScript מתוך ``<script>`` — הכול ברשימה אחת,
    ממוינת לפי שורה. נמדד על ``base.html`` (``_base_template``): מאות
    סימבולים בלי סינון, ושני החיתוכים כאן מצמצמים אותם לעשרות ולבודדים.

    **הסינון הוא בהכלה ולא בתחילית**, וזה מה שהופך את ``#`` לחיתוך
    שימושי: הוא מחזיר עוגני HTML בצורת ``tag#id`` **וגם** סלקטורי id מתוך
    ``<style>``, כלומר הוא חוצה שתי שפות. לכן הטענה הבסיסית כאן היא הכלה,
    ורק ל-``"block "`` מתווספת טענת התחילית — ב-``base.html`` היא נכונה,
    ומקבעת שהחיתוך אינו דולף לשפה אחרת. זו תכונה של התבנית ולא של
    השאילתה: ב-``md_preview.html`` גם ``"block "`` תופס את הסלקטור
    ``#md-content .code-block pre``.

    .. warning::

       **הרווח שבסוף ``"block "`` מכוון, ואל תנקו אותו.** בלעדיו החיתוך
       תופס גם סלקטורי CSS בתבניות אחרות בקורפוס — ``blockquote``, או
       ``#md-content .code-block`` ב-``md_preview.html``. ב-``base.html``
       עצמה, מאז הסרת ה-Onboarding, אין שם שאינו ג'ינג'ה ומכיל ``block``
       (הדוגמה שהייתה, ``isWelcomeBlocking``, ישבה בקוד האשף שהוסר), ולכן
       הטסט הזה **לא ייפול** אם הרווח יוסר — השאילתה רק תהיה פחות מדויקת.

       והרווח בא משלושת האתרים שבונים את השם כ-``f"{kind} {name}"``
       ב-``html.py``. שינוי המפריד באחד מהם, או נרמול רווחים בשם, יפיל
       את הטסט הזה **בלי ששום התנהגות של ``symbol=`` השתנתה** — ולכן
       שתי הטענות למטה נגזרות מהתוצאה ולא מניסוח השאילתה. אם המפריד
       ישתנה, הטסט ייפול על הטענה ולא על הסינון, וההודעה תגיד מה קרה.
    """
    path, mapped = _base_template()
    text = path.read_text(encoding="utf-8")

    found = extract_outline(text, path.name, symbol=probe)

    assert found["total"] < mapped["total"] / 5, (
        f"{path.name}: {note} — הסינון החזיר {found['total']} מתוך "
        f"{mapped['total']}, זה אינו צמצום"
    )
    assert found["total"] > 0
    for row in found["symbols"]:
        assert probe in row["name"], f"{row['name']!r} אינו מכיל {probe!r}"
        if prefixed:
            assert row["name"].startswith(probe), (
                f"{row['name']!r} מכיל {probe!r} אך אינו מתחיל בו. אם המפריד "
                "בשם שונה — זה הטסט שצריך לעדכן, לא הסינון"
            )

    if not prefixed:
        # **וההכלה חייבת לעשות עבודה, לא רק להיות נכונה.** חלק מהשמות
        # הם ``tag#id``, כלומר ה-``#`` יושב בהם באמצע. סינון בתחילית היה
        # מחזיר רק את סלקטורי ה-id ומשמיט את העוגנים — ובלי הטענה הזאת
        # הוא היה עובר בשקט, כי מעטים מתוך מאות הם עדיין "צמצום" וכולם
        # עדיין "מכילים".
        inside = [row["name"] for row in found["symbols"]
                  if not row["name"].startswith(probe)]

        assert inside, (
            f"אף שם אינו נושא {probe!r} באמצע. הסינון הוא בהכלה ולא "
            "בתחילית, וזה מה שמאפשר למצוא גם עוגן בצורת tag#id"
        )


# ---------------------------------------------------------------------------
# התקרה על מספר הסימבולים
#
# קלט קטן שקונה עבודה גדולה: 3MB של ``"<a>"`` נמדדו ב-122.5MB, ו-3MB של
# ``"a{"`` ב-363.0MB — שניהם נכנסים בנוחות לתקרת ה-10MB שלפני הסורק.
# הנימוק המלא, כולל המדידות, יושב ליד הקבוע ב-``_ceiling.py``.
# ---------------------------------------------------------------------------


def _over_the_ceiling(kind):
    """קלט שחוצה את התקרה, לפי המכל שאותו הוא ממלא."""
    over = _ceiling.MAX_SYMBOLS + 1
    return {
        "rows-py": ("a.py", "".join(f"def f{i}(): pass\n" for i in range(over))),
        "rows-css": ("a.css", ".a{}" * over),
        "rows-rst": ("a.rst", "a\n=\n\n" * over),
        "rows-html": ("a.html", "<a id=x></a>" * over),
        "stack-css": ("a.css", "a{" * over),
        "stack-html-tags": ("a.html", "<a>" * over),
        "stack-html-jinja": ("a.html", "{% if a %}" * over),
        "stack-html-pending": (
            "a.html",
            "<script>\n"
            + "".join(f"const f{i} = () =>\n" for i in range(over))
            + "1;\n</script>\n",
        ),
    }[kind]


@pytest.mark.parametrize(
    "kind",
    [
        "rows-py", "rows-css", "rows-html", "rows-rst",
        "stack-css", "stack-html-tags", "stack-html-jinja", "stack-html-pending",
    ],
)
def test_a_file_over_the_symbol_ceiling_returns_no_outline_and_nothing_else(kind):
    """שבעה מכלים, שלוש שפות, והשוואת **המילון כולו**.

    ההשוואה אינה על ``status`` לבדו בכוונה: היעדר ``symbols`` הוא חלק
    מהחוזה ולא פרט. קורא שיקרא ``symbols`` בלי לבדוק ``status`` חייב
    לקבל ``KeyError`` ולא רשימה חלקית שנראית שלמה — זה בדיוק הכשל שכל
    התקרה קיימת כדי למנוע.

    **וארבעה מהמקרים כאן ממלאים מחסנית ולא את רשימת השורות**, וזה מה
    שתקרה על השורות לבדן לא הייתה תופסת: ``"<a>"`` שחוזר מעל התקרה אינו
    מייצר **אף שורה** — אין לו ``id`` — ובכל זאת נמדד ב-122.5MB, כי כל
    תגית ממתינה במחסנית לסוגר שלא יבוא.
    """
    path, text = _over_the_ceiling(kind)

    assert extract_outline(text, path) == {
        "status": "no_outline",
        "reason": "too_many_symbols",
        "max": _ceiling.MAX_SYMBOLS,
    }


def test_exactly_the_ceiling_passes_and_one_more_overflows():
    """הגבול בשני הכיוונים, וזו ההוכחה ש"אינה יורה" ולא רק ש"יורה".

    טסט שבודק רק הצפה עובר גם על תקרה שחוסמת קובץ תקין. שני הכיוונים
    ביחד מקבעים את הגבול המדויק ותופסים off-by-one בין ``>=`` ל-``>``.
    """
    at_the_line = ".a{}" * _ceiling.MAX_SYMBOLS
    one_over = ".a{}" * (_ceiling.MAX_SYMBOLS + 1)

    assert extract_outline(at_the_line, "a.css")["total"] == _ceiling.MAX_SYMBOLS
    assert extract_outline(one_over, "a.css")["reason"] == "too_many_symbols"


def test_the_container_refuses_at_the_boundary_and_not_after_it():
    """הסירוב הוא **בתוך** ``append``, ולכן השיא נשאר חסום.

    זה ה-proxy הדטרמיניסטי לחסימת הזיכרון, בלי למדוד זיכרון בטסט: אם
    הסירוב היה מגיע אחרי ההוספה, המכל היה מגיע ל-``MAX_SYMBOLS + 1``
    ואז נופל — כלומר התשובה נכונה והשיא לא חסום. וזה גם מה שמפריד את
    ``extend`` שמוסיפה אחד-אחד מ-``list.extend`` שמוסיפה את הכול ואז
    תיפול.
    """
    rows = _ceiling.Capped()

    with pytest.raises(_ceiling.TooManySymbols):
        rows.extend({"name": str(i)} for i in range(_ceiling.MAX_SYMBOLS + 5))

    assert len(rows) == _ceiling.MAX_SYMBOLS


def test_the_ceiling_is_one_budget_for_the_whole_file_and_not_one_per_block():
    """תבנית שבה כל שכבה לבדה מתחת לתקרה והסך מעליה.

    זה הטסט היחיד שתופס את הרגרסיה של "שתי רשימות, שני תקציבים": אם
    ``css.read_blocks`` או ``_read_javascript`` בונים רשימה משלהם
    ומחזירים אותה, שתי הרשימות חיות יחד ברגע האיחוד — כלומר פי שתיים
    מהתקרה, מקלט שאפשר לחבר בכוונה. נמדד על אותו קלט: 24.8MB בלי
    תקרה, 18.8MB עם תקרה ושני תקציבים, ו-12.2MB עם תקציב אחד.

    שלוש השכבות כאן: ``id`` ב-HTML, סלקטורים ב-``<style>``, והגדרות
    ב-``<script>``. כל אחת בשליש התקרה, והסך הוא כפליים ממנה.
    """
    third = _ceiling.MAX_SYMBOLS // 3 + 10
    text = (
        "<a id=x></a>" * third
        + "<style>" + ".a{}" * third + "</style>"
        + "<script>\n" + "".join(f"function g{i}() {{}}\n" for i in range(third)) + "</script>\n"
    )

    assert extract_outline(text, "page.html")["reason"] == "too_many_symbols"

    # ובקרה: כל שכבה **לבדה** עוברת, כלומר ההצפה היא מהסך ולא מאחת מהן.
    for layer in (
        "<a id=x></a>" * third,
        "<style>" + ".a{}" * third + "</style>",
        "<script>\n" + "".join(f"function g{i}() {{}}\n" for i in range(third)) + "</script>\n",
    ):
        assert extract_outline(layer, "page.html")["status"] == "ok"


def test_the_ceiling_cannot_fire_without_the_container(monkeypatch):
    """המוטציה על התקרה עצמה: מכל שאינו חוסם.

    מונה שאינו מסוגל להיכשל אינו ראיה, ואותו כלל חל על תקרה. הטסט
    מחליף את המכל ב-``list`` רגיל — כלומר סורק ששכח אותו — ומאמת שהקלט
    שאמור להיחסם חוזר אז ``ok`` עם ``total`` מעל התקרה.

    **והוא עובד רק אם התקרה נקראת בזמן ריצה** דרך ``_ceiling.Capped``.
    אופטימיזציה עתידית שתשמור את המכל בארגומנט ברירת מחדל או בשדה מופע
    תשתיק את ההחלפה הזאת **בשקט**, והטסטים ימשיכו לעבור בזמן שהם בונים
    50,000 שורות אמיתיות בכל ריצה. לכן הטסט הזה מגן גם על הכתובת.
    """
    monkeypatch.setattr(_ceiling, "Capped", list)
    text = ".a{}" * (_ceiling.MAX_SYMBOLS + 1)

    result = extract_outline(text, "a.css")

    assert result["status"] == "ok"
    assert result["total"] > _ceiling.MAX_SYMBOLS


def test_the_rst_ceiling_stops_the_parse_and_not_only_the_answer(monkeypatch):
    """הטסט היחיד כאן שמקבע **עבודה** ולא תשובה.

    ``rows-rst`` שלמעלה עובר גם על מימוש שמפרסר את הקובץ כולו ורק אחר כך
    מסרב — התשובה זהה, והעלות אינה. נמדד על 10MB של כותרת בת תו אחד בכל
    שתי שורות: 18.5 שניות ו-1,132MB כשהפרסור מסתיים, מול 0.30 שניות
    ו-83MB כשהוא נעצר. כלומר הדבר שצריך הגנה הוא נקודת העצירה, ולא
    המילון שחוזר.

    **והמונה הוא בנייה של ``Section`` ולא זמן ולא זיכרון**, כי שני אלה
    תלויים במכונה ובעומס והיו הופכים את הטסט להפכפך. ספירת אובייקטים היא
    דטרמיניסטית: על 200 כותרות ותקרה של 20, מימוש שנעצר בונה 20 ומימוש
    שמסנן פלט בונה 200.

    הייבוא מקומי בכוונה: הקובץ הזה נמנע מייבוא ``services.rst_parser``
    ברמת המודול כדי שהאורקלים שבו לא ייגזרו מהמימוש שהם בודקים, ומונה
    אינו אורקל.
    """
    from services import rst_parser

    monkeypatch.setattr(_ceiling, "MAX_SYMBOLS", 20)
    built = []
    real = rst_parser.Section

    def counting(**fields):
        built.append(1)
        return real(**fields)

    monkeypatch.setattr(rst_parser, "Section", counting)

    result = extract_outline("a\n=\n\n" * 200, "a.rst")

    assert result == {"status": "no_outline", "reason": "too_many_symbols", "max": 20}
    # **חסם ולא מספר מדויק, וזה מכוון.** 20 נכנסו, ועוד אחד נבנה ונדחה —
    # הארגומנט מחושב לפני הקריאה ל-``add_section`` — ולכן היום זה 21.
    # אבל הריפקטור שה-docstring של ``add_section`` מתאר כחלופה (בניית
    # השדות בתוך הפונקציה במקום העברת אובייקט) ייתן 20, ואז השוואה
    # מדויקת הייתה נופלת עם ההודעה "הפרסור לא נעצר" — כלומר מאשימה
    # בדיוק בהיפוך ממה שקרה. ההבטחה שצריך לשמור היא חסימת העבודה:
    # מימוש שמסנן פלט בונה 200.
    assert len(built) <= 21, f"נבנו {len(built)} סקשנים — הפרסור לא נעצר על התקרה"


def test_the_rst_scanner_passes_its_own_ceiling_and_does_not_lean_on_the_parser_default(monkeypatch):
    """הסורק אומר את התקרה שלו בעצמו — ``_ceiling.MAX_SYMBOLS`` — בכל קריאה לפארסר.

    **פין, לא תיקון (#3420):** כשברירת המחדל של ``max_sections`` ב-``rst_parser``
    יושרה ל-``MAX_SECTIONS``, האישו דרש שהסורק יישאר לא-מושפע, וש"זה ייאמר
    בטסט ולא בהיגיון". המספר כאן הוא של המפה — כותרות ותוויות יחד, דרך
    ``Capped`` — ולכן הוא עובר במפורש גם כששני המספרים שווים. מוטציה שמוחקת
    את הארגומנט מפילה את זה; ריצה על הקוד שלפני #3420 עוברת, וזה מכוון.
    """
    from services import rst_parser

    passed: list[dict] = []
    real = rst_parser.parse_document

    def spy(text, **kwargs):
        passed.append(dict(kwargs))
        return real(text, **kwargs)

    monkeypatch.setattr(rst_parser, "parse_document", spy)

    names = [row["name"] for row in extract_outline("a\n=\n\nb\n-\n\n", "a.rst")["symbols"]]

    assert names == ["a", "a.b"]
    assert passed == [{"max_sections": _ceiling.MAX_SYMBOLS}], (
        f"הסורק נשען על ברירת המחדל של הפארסר במקום לומר את התקרה שלו: {passed}")


def test_the_tool_reports_the_ceiling_through_the_real_path(monkeypatch):
    """דרך ``repo_handlers.get_repo_file`` ולא רק דרך ``extract_outline``.

    שם יש עימוד ותקציב בתים שאינם בסורק, ולפי ``TESTING-PATTERNS`` T1
    הצרכן נוגע בזה דרך הכלי. התקרה מונמכת כדי שהטסט לא יבנה 50,000
    שורות בכל ריצה.
    """
    monkeypatch.setattr(_ceiling, "MAX_SYMBOLS", 20)

    out = repo_handlers.get_repo_file(
        _backend(".a{}" * 25), repo="r", path="a.css", outline=True
    )

    assert out["ok"] is True
    assert out["status"] == "no_outline"
    assert out["reason"] == "too_many_symbols"
    assert out["max"] == 20
    assert "symbols" not in out
    assert "truncated" not in out
    assert "total" not in out


#: הוספה לרשימה שתת-מחלקה של ``list`` **אינה** יכולה לחסום, כי היא אינה
#: עוברת דרך ``append`` או ``extend``. נמדד מול מכל חסום ב-3: כל אחת מהן
#: הכניסה 9 פריטים בשקט.
_ROUTES_THE_CONTAINER_CANNOT_BLOCK = (
    "augmented assignment, slice assignment, insert, list.append"
)


def _capped_names(tree):
    """שמות המשתנים בקובץ שאמורים להיות מכל חסום.

    **נגזר מהמבנה ולא מצורת הטקסט**, וזה מה שמפריד בין ``rows += [row]``
    לבין ``index += 1``: שני אלה נראים זהים לרג'קס, והשני הוא קידום
    מספר שלם שאין לו שום קשר לתקרה.

    שני מקורות, ושניהם קריאים מהקוד: משתנה שמקבל ``_ceiling.Capped()``,
    ופרמטר שמוכרז ``list[dict[str, Any]]`` — כלומר רשימת השורות של
    הקורא, שעוברת פנימה ונשארת אותו מכל.
    """
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            owner = node.func.value
            if (
                node.func.attr == "Capped"
                and isinstance(owner, ast.Name)
                and owner.id == "_ceiling"
            ):
                parent_targets = getattr(node, "_targets", [])
                names.update(parent_targets)
        if isinstance(node, ast.FunctionDef):
            for arg in node.args.args:
                if arg.annotation is not None and ast.unparse(arg.annotation).replace(
                    " ", ""
                ) == "list[dict[str,Any]]":
                    names.add(arg.arg)
    return names


def _annotate_assignment_targets(tree):
    """מקשר כל ``Capped()`` לשם שהוא הושם לתוכו."""
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
        elif isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
        if targets and isinstance(node.value, ast.Call):
            node.value._targets = targets  # type: ignore[attr-defined]


def test_no_scanner_reaches_a_symbol_list_through_a_route_the_container_cannot_block():
    """המכל חוסם ``append`` ו-``extend`` בלבד, ולכן צריך גם את זה.

    תת-מחלקה של ``list`` מיישמת רק את מה שהיא דורסת. חמש דרכי הוספה
    אחרות עוקפות אותה **בשקט** — נמדד, לא הונח: ``rows += [...]``,
    ``rows[len(rows):] = [...]``, ``list.append(rows, x)``,
    ``rows.insert(0, x)`` ו-``list.extend(rows, ...)`` כולן הכניסו 9
    פריטים למכל שחסום ב-3.

    מכל שנראה כמו הגנה מלאה ואינו כזה מייצר **ביטחון שווא**, וזה בדיוק
    מה שהוא בא למנוע. הבדיקה כאן היא על **המקור** ולא על התנהגות, כי
    התנהגות אפשר לבדוק רק במסלול שכבר קיים — ומה שצריך לתפוס הוא
    המסלול שעוד לא נכתב.

    **והיא עוברת דרך ``ast`` ולא דרך רג'קס, וזה לא העדפת סגנון.** רג'קס
    על ``+=`` תופס גם את ``index += 1`` — 35 מופעים כאלה בשלושת הסורקים —
    וגם טקסט בתוך docstring שמזכיר את הצורות האסורות. ``ast`` רואה
    מבנה: איזה משתנה הוא מכל, ומה נעשה בו.

    נמדד על הקוד של היום: אפס מסלולים.
    """
    scanners = sorted((_REPO_ROOT / "mcp_server" / "outline_scanners").glob("*.py"))
    assert scanners, "לא נמצאו סורקים"

    offenders = []
    for path in scanners:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        _annotate_assignment_targets(tree)
        capped = _capped_names(tree)

        for node in ast.walk(tree):
            where = f"{path.name}:{getattr(node, 'lineno', 0)}"

            # ``rows += [...]`` — הוספה שאינה עוברת ב-``extend``.
            if (
                isinstance(node, ast.AugAssign)
                and isinstance(node.op, ast.Add)
                and isinstance(node.target, ast.Name)
                and node.target.id in capped
            ):
                offenders.append(f"{where} += על {node.target.id}")

            # ``rows[len(rows):] = [...]`` — השמה ל-slice.
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Subscript)
                        and isinstance(target.slice, ast.Slice)
                        and isinstance(target.value, ast.Name)
                        and target.value.id in capped
                    ):
                        offenders.append(f"{where} השמה ל-slice של {target.value.id}")

            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner, attr = node.func.value, node.func.attr
                # ``rows.insert(...)``
                if (
                    attr == "insert"
                    and isinstance(owner, ast.Name)
                    and owner.id in capped
                ):
                    offenders.append(f"{where} insert על {owner.id}")
                # ``list.append(rows, x)`` — קריאה שעוקפת את הדריסה.
                if (
                    isinstance(owner, ast.Name)
                    and owner.id == "list"
                    and attr in {"append", "extend", "insert"}
                ):
                    offenders.append(f"{where} list.{attr} בקריאה ישירה")

    assert offenders == [], (
        f"מסלול הוספה שהמכל אינו חוסם ({_ROUTES_THE_CONTAINER_CANNOT_BLOCK}). "
        "אם הוא באמת נחוץ — צריך בדיקת אורך מפורשת לידו ולא הסתמכות על "
        f"המכל: {offenders}"
    )


@pytest.mark.parametrize(
    ("css", "in_a_template", "in_a_css_file"),
    [
        pytest.param(
            ".a,\n{# c #}\n.b {\n  color: red;\n}\n",
            [(".a, .b", 1, 5)],
            [(".a,", 1, 2), (".b", 3, 5)],
            id="inside-a-multi-line-prelude",
        ),
        pytest.param(
            ".a, {# c #} .b {\n  color: red;\n}\n",
            [(".a, .b", 1, 3)],
            [(".a,", 1, 1), (".b", 1, 3)],
            id="inside-a-prelude-on-one-line",
        ),
        pytest.param(
            "{# TODO .x { #}\n.a {\n  color: red;\n}\n",
            [(".a", 2, 4)],
            [("# TODO .x", 1, 1), (".a", 2, 4)],
            id="a-comment-holding-an-unbalanced-brace",
        ),
        pytest.param(
            "{# don't #}\n.a {\n  color: red;\n}\n",
            [(".a", 2, 4)],
            [("# don't #} .a", 1, 4)],
            id="a-comment-holding-an-apostrophe",
        ),
        pytest.param(
            "@media print{#a{color:red}}\n.b{color:blue}\n",
            [("@media printa", 1, 1), (".b", 2, 2)],
            [("#a", 1, 1), ("@media print", 1, 1), (".b", 2, 2)],
            id="minified-css-with-an-id-selector",
        ),
    ],
)
def test_a_jinja_comment_is_read_by_the_language_of_the_file(css, in_a_template, in_a_css_file):
    """``{#`` הוא הערה בתבנית ובלוק פותח בקובץ ``.css``, ושתיהן נמדדו.

    **אלה שני התווים היחידים שבהם שתי השפות מתנגשות באמת**, ואין תכונה
    מקומית בטקסט שמפרידה ביניהן — ``{#a{`` ממוזער ו-``{# a #}`` נראים
    זהים לכל בדיקה נקודתית. מה שמפריד הוא מי הקורא, וזה מידע שהסורק
    כבר מחזיק.

    **בקובץ** ``.css``: אומת ב-Chromium 141 ש-``@media print{#a{…}}``
    ואחריו ``.b{…}`` נותן **שני** כללים. סורק שקרא שם ``{#`` כפותח
    הערה החזיר רשימה **ריקה** על קובץ מלא.

    **בתבנית**: אומת ב-Jinja 3.1.6 ש-``{# note #}``,
    ``{# don't do this #}`` ו-``{# TODO .x { #}`` כולם הערות שנמחקות —
    גם עם גרש בתוכן וגם עם ``{`` בתוכן. וש-``@media print{#a{…}}``
    בתבנית מחזיר ``TemplateSyntaxError: Missing end of comment tag``,
    כלומר **תבנית שבה ``{#`` אינו הערה אינה מתרנדרת בכלל**. לכן בהקשר
    תבנית אין אי-בהירות, ואין צורך בשום תנאי.

    **ולכן העמודה השלישית כאן אינה "התוצאה הנכונה" אלא ההסכמה עם
    הדפדפן על קלט שאינו תבנית.** בקובץ ``.css`` הערת Jinja היא קלט
    חסר-משמעות, והסורק נדיב שם מהדפדפן — אותה עמדה מוצהרת שכבר נלקחה
    למבנה Jinja שלא נסגר.
    """
    template = f"<style>\n{css}</style>\n"
    inside = [
        (row["name"], row["start"] - 1, row["end"] - 1)
        for row in extract_outline(template, "page.html")["symbols"]
        if row["name"] != "style"
    ]

    assert inside == in_a_template
    assert [
        (row["name"], row["start"], row["end"]) for row in _css(css)["symbols"]
    ] == in_a_css_file


@pytest.mark.parametrize("quote", ["'", '"'], ids=["single", "double"])
def test_a_css_string_that_is_never_closed_ends_at_the_line_break(quote):
    """מחרוזת ב-CSS נגמרת בסוף שורה, ולכן היא אינה מוחקת את מה שאחריה.

    **נמדד ב-Chromium 141:** ``.x{content:'oops`` ואז ``}`` בשורה הבאה
    ואז ``.b{…}`` נותן שם **שני** כללים — המחרוזת נקטעת בסוף השורה,
    ה-``}`` סוגר את ``.x``, ו-``.b`` הוא כלל בפני עצמו. גרסה קודמת בלעה
    כאן עד סוף הקובץ, ולכן ``.b`` **נעלם מהמפה** לגמרי: תשובת הצלחה עם
    סימבול חסר, אותה מחלקה שבה מבנה Jinja שלא נסגר מחק את מה שמתחתיו.

    גרש בודד בקובץ הוא טעות הקלדה נפוצה לגמרי, ולכן זה אינו קלט
    תיאורטי.
    """
    text = f".x{{content:{quote}oops\n}}\n.b{{color:red}}\n"

    rows = [(row["name"], row["start"], row["end"]) for row in _css(text)["symbols"]]

    assert rows == [(".x", 1, 2), (".b", 3, 3)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            ".x {\n  content: 'oops\\\n  more';\n}\n.b { color: red }\n",
            [(".x", 1, 4), (".b", 5, 5)],
            id="an-escaped-line-break",
        ),
        pytest.param(
            ".x{content:'a\\'}'}\n.b{color:red}\n",
            [(".x", 1, 1), (".b", 2, 2)],
            id="an-escaped-quote-holding-a-brace",
        ),
    ],
)
def test_a_backslash_inside_a_css_string_escapes_the_next_character(text, expected):
    """שתי הבקרות של ``\\``, וכל אחת מכסה חצי אחר של ההבטחה.

    **סוף שורה מחורג ממשיך את המחרוזת** — נמדד ב-Chromium 141:
    ``content:'oops\\`` ואז ``more'`` חוזר כמחרוזת אחת, ``"oops more"``.
    בלי הבקרה הזאת, "מחרוזת נגמרת בסוף שורה" היה הופך לכלל גורף מדי
    וקוטע גם המשך חוקי.

    **ומרכאה מחורגת אינה סוגרת** — וזו הבקרה שבודקת שהדילוג הוא שני
    תווים ולא אחד. ``content:'a\\'}'`` מכיל ``}`` בתוך המחרוזת, ולכן
    דילוג של תו אחד סוגר את המחרוזת מוקדם, ה-``}`` שבתוכה סוגר את
    הבלוק, והשם שיוצא הוא ``'} .b`` — זבל, ועוד תוך כדי שהוא גורר את
    ``.b`` לתוכו. הצורה עם סוף שורה לבדה אינה מבדילה כאן, ולכן שתיהן.
    """
    rows = [(row["name"], row["start"], row["end"]) for row in _css(text)["symbols"]]

    assert rows == expected


def test_a_comment_above_a_selector_is_not_part_of_its_name():
    """ההערה מוסרת מה-prelude, וה-``start`` הוא הסלקטור ולא ההערה.

    זה הדבר המרכזי בסורק הזה, ואב-טיפוס שלא עשה אותו נמדד: הוא החזיר שם
    באורך 1,699 בתים שהוא הערה בעברית, ניפח את מונה הסלקטורים
    הרב-שורתיים מ-448 ל-867, וספר ``@media`` 37 במקום 68.

    **וההערה אינה שוברת את הסלקטור**: ``.a /* x */ .b`` הוא סלקטור אחד
    חוקי, ולכן שני חלקיו נשארים בשם.
    """
    text = (
        "/* ============\n"
        "   הסבר ארוך על הכלל הבא\n"
        "   ============ */\n"
        ".card {\n"
        "  color: red;\n"
        "}\n"
        ".a /* למה */ .b {\n"
        "  color: blue;\n"
        "}\n"
    )

    assert [(row["name"], row["start"]) for row in _css(text)["symbols"]] == [
        (".card", 4),
        (".a .b", 7),
    ]


def test_a_selector_spread_over_several_lines_starts_on_its_first_line():
    """סלקטור מרובה שפרוס על כמה שורות הוא שם אחד, ו-``start`` הוא הראשונה.

    ``base.html`` מכיל את המקרה בפועל — שמונה שורות של סלקטור לפני
    ה-``{`` — ובקורפוס יש 448 כאלה.

    **והטענה היא על השם המנורמל, לא רק על ספירת הפסיקים.** ספירת פסיקים,
    ``start`` ו-``end`` כולם נכונים גם בלי הנרמול לרווח יחיד — נמדד:
    הסרת הנרמול משאירה את הטסט הזה ירוק. השם עצמו הוא מה שהצרכן מקבל
    ומזין ל-``symbol=``, ולכן הוא זה שצריך להיות כתוב כאן.
    """
    text = (
        '[data-theme-type="custom"] .btn:active,\n'
        '[data-theme^="shared:"] .btn:focus,\n'
        '[data-theme^="shared:"] .btn.disabled {\n'
        "  opacity: 0.8;\n"
        "}\n"
    )
    symbols = _css(text)["symbols"]

    assert len(symbols) == 1
    assert symbols[0]["start"] == 1
    assert symbols[0]["end"] == 5
    assert symbols[0]["name"] == (
        '[data-theme-type="custom"] .btn:active, '
        '[data-theme^="shared:"] .btn:focus, '
        '[data-theme^="shared:"] .btn.disabled'
    )


def test_the_at_rules_keep_their_prelude_and_their_children_stay_flat():
    """``@media`` ו-``@supports`` הם העיקר, וההשתייכות נקראת מהטווח.

    הבן אינו מקבל תחילית — אותה החלטה שנקבעה ל-HTML: מי שרוצה לדעת למה
    הוא שייך קורא את טווח השורות, ולא שם מנוקד שיתארך בכל רמה.
    """
    text = (
        "@media (max-width: 768px) {\n"
        "  .card {\n"
        "    display: none;\n"
        "  }\n"
        "}\n"
        "@supports (display: grid) {\n"
        "  .grid {\n"
        "    display: grid;\n"
        "  }\n"
        "}\n"
    )

    assert [(row["name"], row["start"], row["end"]) for row in _css(text)["symbols"]] == [
        ("@media (max-width: 768px)", 1, 5),
        (".card", 2, 4),
        ("@supports (display: grid)", 6, 10),
        (".grid", 7, 9),
    ]


@pytest.mark.parametrize("keyword", ["@keyframes", "@-webkit-keyframes"])
def test_the_steps_inside_keyframes_are_not_symbols(keyword):
    """``0%`` ו-``to`` הם רעש ולא ניווט, ולכן צעד אינו סימבול.

    **נמדד ב-CSSOM של Chromium 141.0.7390.37 ולא נכתב מהזיכרון:** הילדים
    של ``@keyframes`` הם ``CSSKeyframeRule`` עם ``keyText`` ובלי
    ``selectorText``, בזמן ש-``@media``, ``@supports``, ``@layer``,
    ``@container`` ו-``@scope`` כולם מחזירים ``CSSStyleRule`` עם סלקטור.
    באותה מדידה ``@-webkit-keyframes`` מופה לאותו ``CSSKeyframesRule``,
    ולכן תחילית הספק מטופלת — ואינה ניחוש.
    """
    text = f"{keyword} spin {{\n  0% {{ opacity: 0 }}\n  to {{ opacity: 1 }}\n}}\n"

    assert [(row["name"], row["start"], row["end"]) for row in _css(text)["symbols"]] == [
        (f"{keyword} spin", 1, 4)
    ]


def test_a_minified_file_gives_every_block_the_one_line_it_sits_on():
    """התנהגות מוצהרת, לא באג — וזו הסיבה שהיא כתובה גם בתיעוד.

    קובץ ממוזער הוא שורה אחת, ולכן כל בלוק בו מתחיל ונגמר באותה שורה.
    זה נכון: ה-``start``/``end`` מצביעים למקום שבו הבלוק באמת יושב,
    והחוזה הוא שאפשר להמשיך מהם ל-``lines=``. סוכן שיראה מפה שכולה
    "שורה 1" עלול להסיק שהסורק שבור, ולכן זה נאמר במפורש.

    ``webapp/static/libs/pickr/nano.min.css`` הוא המקרה האמיתי: 9KB
    בשורה אחת, שממנה יוצאים 61 בלוקים.
    """
    text = ".a{color:red}.b{color:blue}@media (min-width:1px){.c{color:teal}}"
    symbols = _css(text)["symbols"]

    assert len(symbols) == 4
    assert {row["start"] for row in symbols} == {1}
    assert {row["end"] for row in symbols} == {1}


# ---------------------------------------------------------------------------
# התפר: גוף של ``<style>`` נסרק על ידי סורק ה-CSS
#
# בתבניות של הפרויקט יושבות 13,297 שורות בתוך בלוקי ``<style>`` — כמעט
# כמו בכל קובצי ה-CSS יחד — ו-``dashboard.html`` החזיר אותן קודם כסימבול
# אחד בן 1,442 שורות. זה בדיוק הכשל ש-``<script>`` תוקן ממנו.
# ---------------------------------------------------------------------------


def test_a_style_block_is_a_map_and_not_just_a_boundary():
    """הקריטריון של התפר, על התבנית האמיתית.

    ``base.html`` מחזיק את מקור האמת של טוקני הערכה: ה-``:root`` הגלובלי
    ושבעת בלוקי ``:root[data-theme="..."]`` יושבים בתוך בלוק ``<style>``
    בתוך התבנית ולא בקובץ CSS. עד שהתפר נחבר, "איפה ``--primary``
    מוגדר" לא היה נגיש לאף אחד מהסורקים.
    """
    path = _TEMPLATES / "base.html"
    if not path.exists():  # pragma: no cover
        pytest.skip("base.html לא קיים")
    text = path.read_text(encoding="utf-8")

    symbols = extract_outline(text, str(path))["symbols"]
    blocks = [row for row in symbols if row["name"].startswith("style")]
    biggest = max(blocks, key=lambda row: row["end"] - row["start"])

    assert biggest["end"] - biggest["start"] > 200, "הקובץ השתנה — אין בלוק גדול"

    inside = _inside(text, "style")
    within = [row for row in inside if biggest["start"] < row["start"] <= biggest["end"]]

    assert len(within) >= 10, f"{biggest} הוחזר כבלוק אטום"

    roots = {row["name"] for row in within if row["name"].startswith(":root")}

    assert ":root" in roots, "ה-:root הגלובלי אינו במפה"
    assert any('data-theme="dark"' in name for name in roots), "בלוקי הערכה אינם במפה"


#: תגית שגוף האלמנט שלה אינו נפרס כ-HTML. **הרשימה נמדדה ב-Chromium
#: 141.0.7390.37 ולא נכתבה מהזיכרון:** ``<style>`` שיושב בתוך גוף של
#: ``script``, ``textarea`` או ``title``, וכן בתוך הערת HTML, נותן
#: ``document.querySelectorAll("style").length == 0`` — כלומר הוא אינו
#: אלמנט סגנון בכלל, אלא טקסט.
_RAWTEXT_BODY = re.compile(
    r"<(script|textarea|title)\b[^>]*>.*?(?:</\1|\Z)", re.IGNORECASE | re.DOTALL
)
_HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
#: הערת Jinja. **היא נמחקת בזמן הרינדור, לפני שהדפדפן רואה משהו** — נמדד
#: ב-Jinja 3.1.6: ``{# ה-<title> של הלשונית #}<style>.a{color:red}</style>``
#: מרונדר ל-``<style>.a{color:red}</style>``. לכן תגית שכתובה בתוך הערה כזו
#: אינה תגית, ואין לה גוף לנטרל. בלעדיה, ``<title>`` שהוזכר בהערה ב-
#: ``index.html`` "פתח" גוף RAWTEXT עד סוף הקובץ, והמונה ספר 0 בלוקים מול
#: 32 שהסורק מצא. הסורק, שמדלג על הערות Jinja לפני כל דבר אחר
#: (``_read_template`` ב-``mcp_server/outline_scanners/html.py``), הוא שצדק.
_JINJA_COMMENT = re.compile(r"\{#.*?(?:#\}|\Z)", re.DOTALL)
_STYLE_OPENING = re.compile(r"<style\b[^>]*>", re.IGNORECASE)
_DECLARED_TYPE = re.compile(r"""\btype\s*=\s*["']?([^"'>]*)""", re.IGNORECASE)


def _style_bodies(text):
    """גוף כל בלוק ``<style>`` בתבנית שהדפדפן באמת מחיל.

    **שני סינונים, ושניהם נמדדו בדפדפן ולא הונחו.**

    הראשון: רג'קס על הטקסט הגולמי הוא **חסם עליון ולא ספירה מדויקת**,
    בדיוק כמו חסם ה-``id="`` ב-HTML. ``admin_observability.html`` מכיל
    ``<style>`` בתוך template literal של JavaScript, ושם הוא מחרוזת
    ולא אלמנט — הסורק צודק שהוא אינו מדווח אותו, והמונה הוא זה שהיה
    שגוי. האזורים המנוטרלים נמדדו: הערת HTML, ``script``, ``textarea``
    ו-``title``, כולם מחזירים אפס אלמנטי סגנון.

    השני: ``type`` שאינו ``text/css`` אינו יוצר גיליון סגנון, וגם
    ``text/css; charset=utf-8`` אינו — פרמטרים נדחים. **וההשוואה מדויקת
    ובלי קיצוץ רווחים**, כי ``<style type=" text/css ">`` אינו יוצר
    גיליון — נמדד. זו נקודה שקל להחמיץ, כי ל-``<script>`` זה הפוך
    ו-``type=" text/javascript "`` **כן** רץ.

    **ולפני שני הסינונים — מה ש-Jinja מוחק.** הדפדפן מקבל את התבנית
    אחרי הרינדור, ולכן הערות Jinja נמחקות קודם (``_JINJA_COMMENT``), ושני
    הסינונים, וגם החיפוש של ``</style``, רצים על מה שנשאר. הגוף עצמו נחתך
    מהטקסט המקורי, באותם מיקומים, כי ``_structural_blocks`` מטפל בעצמו
    בהערת Jinja שבתוך CSS.

    **הגבולות נגזרים מהטקסט הגולמי ולא מהסימבולים שהסורק החזיר**, וזו
    כל הנקודה: מונה ששואב את הגבולות מהמימוש מעמיד את שני צידי ההשוואה
    על מקור אחד, וקריסה חלקית עוברת אותו בשקט. הנטרול נכתב כאן בנפרד
    ואינו נקרא מהמימוש.
    """
    # רווחים באורך ההערה, כדי שהמיקומים יישארו כמו בטקסט המקורי
    rendered = _JINJA_COMMENT.sub(lambda found: " " * len(found.group(0)), text)
    masked = list(rendered)
    for pattern in (_HTML_COMMENT, _RAWTEXT_BODY):
        for found in pattern.finditer(rendered):
            masked[found.start():found.end()] = " " * (found.end() - found.start())
    masked = "".join(masked)

    for found in _STYLE_OPENING.finditer(masked):
        declared = _DECLARED_TYPE.search(found.group(0))
        if declared and declared.group(1).casefold() not in {"", "text/css"}:
            continue
        closing = re.search(r"</style", rendered[found.end():], re.IGNORECASE)
        stop = (found.end() + closing.start()) if closing else len(text)
        yield text[found.end():stop]


def _style_prefixes(text):
    """התחיליות שסימבול CSS בתוך ``<style id=...>`` נושא.

    **נגזרות מהטקסט הגולמי ולא מהשמות שהסורק החזיר.** זו כל הנקודה של
    אורקל: אם התחילית נלקחת מהפלט שנבדק, אי אפשר לדעת אם היא נכונה.
    """
    found = set()
    for opening in _STYLE_OPENING.finditer(text):
        anchor = re.search(r"""\bid\s*=\s*["']?([^"'>\s]*)""", opening.group(0))
        if anchor and anchor.group(1):
            found.add(f"style#{anchor.group(1)}.")
    return found


def _selector_head(name, prefixes):
    """ראש הסלקטור מתוך שם שדווח, בלי התחילית של הבלוק.

    **הסרת התחילית לפי התווית, ולא "כל מה שאחרי ה-``#`` הראשון".**
    הצורה השנייה נראית פשוטה יותר והיא שגויה: סלקטור יכול להכיל ``#``
    בעצמו (``#sidebar``), וגם ה-``id`` של הבלוק מכיל אותו. נמדד: היא
    נותנת חמש הפרות שקריות על קוד נקי לגמרי.
    """
    for prefix in prefixes:
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    return name.split(",")[0].split(" ")[0]


def test_every_css_symbol_in_a_style_block_starts_on_a_line_that_carries_it():
    """אורקל השורה **לתפר**, על כל התבניות.

    לתפר הייתה עד כאן בדיקת **ספירה** בלבד: כמה סימבולים יש בבלוקי
    ``<style>``. ספירה נכונה אינה אומרת דבר על המיקום — סימבול שזז
    בשורה אחת נותן אותה ספירה. וזה לא היפותטי: **מוטציה שמזיזה כל
    ``start`` ו-``end`` באחת עוברת את כל החבילה** כשהבדיקה הזאת חסרה,
    ונופלת עליה ב-1,995 הפרות.

    זה מה שהופך את ה-``start`` לשימושי: הצרכן מזין אותו ל-``lines=``.
    """
    misplaced = []
    for path in _templates():
        text = path.read_text(encoding="utf-8")
        lines = text.split("\n")
        prefixes = _style_prefixes(text)
        for row in _inside(text, "style"):
            head = _selector_head(row["name"], prefixes)
            if head and head not in lines[row["start"] - 1]:
                misplaced.append(
                    (path.name, row["name"][:40], row["start"],
                     lines[row["start"] - 1][:50])
                )

    assert misplaced == []


def test_every_css_range_in_a_style_block_is_balanced_in_braces():
    """אורקל האיזון **לתפר**, על כל התבניות.

    נגזר מהטקסט ולא מהמימוש, ולכן אינו יכול "להסכים" עם באג: ``end``
    מוקדם בשורה אחת משאיר ``{`` בלי ``}``. אותה מוטציה של הזזה באחת
    נופלת כאן ב-1,378 הפרות.

    **מבני Jinja אינם דורשים טיפול כאן**, וזה נמדד ולא הונח:
    ``{% ... %}`` ו-``{{ ... }}`` שניהם מאוזנים בסוגריים מסולסלים
    בעצמם, ולכן הם אינם מסיטים את המונה.
    """
    broken = []
    for path in _templates():
        text = path.read_text(encoding="utf-8")
        lines = text.split("\n")
        for row in _inside(text, "style"):
            body = "\n".join(lines[row["start"] - 1 : row["end"]])
            body = re.sub(r"/\*.*?\*/", " ", body, flags=re.S)
            if body.count("{") != body.count("}"):
                broken.append((path.name, row["name"][:40], row["start"], row["end"]))

    assert broken == []


@pytest.mark.parametrize(
    ("prelude", "note"),
    [
        pytest.param("{{ sel }}", "כל ה-prelude הוא ביטוי Jinja", id="jinja-expression"),
        pytest.param("{# note #}", "הערת Jinja", id="jinja-comment"),
    ],
)
def test_a_style_block_whose_prelude_vanishes_agrees_with_the_seam_counter(prelude, note):
    """שני צידי מונה התפר חייבים להסכים גם כשה-prelude נעלם.

    ``<style>`` שכל ה-prelude שלו הוא ``{{ sel }}`` מייצר **שם ריק**,
    ו-``_report`` משמיט בלוק בלי שם — החלטה מוצהרת עם טסט משלה. אבל
    האורקל מודל כל ``{`` מבני כסימבול, ולכן על הקלט הזה הוא מצפה לאחד
    ומוצא אפס: המימוש צודק והמונה הוא שהיה שגוי.

    בקורפוס אין תבנית בצורת ``{{ sel }}``, אבל **יש שתי הערות Jinja**
    בבלוקי ה-``<style>`` של ``base.html`` — ושתיהן בלוק מאוזן בלי
    prelude. כלומר זה לא מקרה תיאורטי, וזה גם מה שמאפשר להשמיט את
    ``{#`` מרשימת פותחי ה-Jinja בסורק: הערה נעלמת מעצמה.
    """
    text = f"<style>\n{prelude} {{\n  color: red;\n}}\n.after {{\n  color: blue;\n}}\n</style>\n"

    found = _inside(text, "style")
    blocks = _structural_blocks(text[text.index(">") + 1 : text.index("</style")])
    expected = len(blocks) - _keyframe_steps(blocks) - _nameless_blocks(blocks)

    assert [row["name"] for row in found] == [".after"], note
    assert len(found) == expected, (
        f"{note}: המימוש אומר {len(found)} והמונה {expected}"
    )


def test_the_style_blocks_hold_exactly_the_css_blocks_that_are_in_them():
    """מונה התפר, על כל התבניות: כל ``{`` מבני בגוף ``<style>`` הוא סימבול.

    ההשוואה מדויקת ולא חסם, כשצעדי ``@keyframes`` נספרים בנפרד — הם
    אינם סימבולים.
    """
    for path in _templates():
        text = path.read_text(encoding="utf-8")
        expected = 0
        for body in _style_bodies(text):
            blocks = _structural_blocks(body)
            expected += (
                len(blocks) - _keyframe_steps(blocks) - _nameless_blocks(blocks)
            )

        found = _inside(text, "style")

        assert len(found) == expected, (
            f"{path.name}: {len(found)} סימבולים בבלוקי style "
            f"מול {expected} בלוקים בטקסט הגולמי"
        )


@pytest.mark.parametrize(
    "declared",
    [
        pytest.param('type="text/plain"', id="plain"),
        pytest.param('type="text/css; charset=utf-8"', id="css-with-parameters"),
        pytest.param('type=" text/css "', id="css-with-spaces"),
        pytest.param('type="text/css "', id="css-with-a-trailing-space"),
        pytest.param('type=" "', id="whitespace-only"),
    ],
)
def test_a_style_block_that_the_browser_does_not_apply_is_not_scanned(declared):
    """**נמדד ב-Chromium 141, ולא נכתב מהזיכרון.**

    ``type="text/plain"`` אינו יוצר ``sheet`` בכלל, ו-
    ``type="text/css; charset=utf-8"`` **גם הוא לא** — פרמטרים נדחים,
    בדיוק כמו ב-essence match של ``<script>``.

    **ושלושת מקרי הרווחים הם ההפתעה, ולכן הם כאן.** ל-``<style>``
    ההתאמה מדויקת: ``type=" text/css "``, ``type="text/css "``,
    ``type="\ttext/css\n"`` ואפילו ``type=" "`` כולם מחזירים
    ``sheet == null``. ל-``<script>`` זה **הפוך** — רווחים מקוצצים ו-
    ``type=" text/javascript "`` רץ. שני התגים נבדלים באמת, ולכן שני
    הקודים נבדלים, וזה בדיוק המקום שבו "אחד כמו השני" נראה נכון והוא
    שגוי.
    """
    text = f"<style {declared}>\n.card {{\n  color: red;\n}}\n</style>\n"
    symbols = extract_outline(text, "page.html")["symbols"]

    assert [row["name"] for row in symbols] == ["style"]


@pytest.mark.parametrize(
    "declared",
    [
        pytest.param("", id="absent"),
        pytest.param('type=""', id="empty"),
        pytest.param('type="text/css"', id="css"),
        pytest.param('type="TEXT/CSS"', id="mixed-case"),
    ],
)
def test_a_style_block_the_browser_does_apply_is_scanned(declared):
    """בקרה הפוכה, מאותה מדידה: ארבעת המקרים שכן יוצרים ``sheet``."""
    text = f"<style {declared}>\n.card {{\n  color: red;\n}}\n</style>\n"
    symbols = extract_outline(text, "page.html")["symbols"]

    assert [row["name"] for row in symbols] == ["style", ".card"]


def test_a_concise_arrow_whose_body_starts_after_many_comments_stays_linear():
    """"האם גוף החץ התחיל" נגזר מהיסט, ולא מסריקה חוזרת בכל שורה.

    ``const f = () =>`` ואחריו רצף הערות משאיר את החץ **ממתין**, וכל
    ירידת שורה שאלה מחדש "האם התחיל גוף" בסריקה מ-``body_from`` עד כאן.
    זו סריקה של כל מה שנצבר, בכל שורה — נמדד: פי ארבע לכל הכפלה (4.05,
    3.71, 3.99), 80KB ב-1.72 שניות, ובהסקה לתקרת ה-10MB שעות. אחרי
    התיקון 0.0031 שניות על אותו קלט, פי 554, וגדילה של פי 1.8.

    זה חשוב כי ``get_repo_file`` הוא פונקציה סינכרונית, וה-SDK של MCP
    קורא לה ישירות — כלומר קלט אחד כזה נועל את הלולאה ולא רק את הבקשה
    שלו. הסף רחב בכוונה, כמו בשאר טסטי הלינאריות: הוא מפריד בין לינארי
    לריבועי ואינו מודד ביצועים.
    """
    text = "<script>\nconst f = () =>\n" + "// filler comment line\n" * 6_000 + "1;\n</script>\n"

    started = time.perf_counter()
    symbols = extract_outline(text, "page.html")["symbols"]
    elapsed = time.perf_counter() - started

    assert [row["name"] for row in symbols] == ["script", "f"]
    assert elapsed < 2.0, f"{elapsed:.2f} שניות על {len(text) / 1000:.0f}KB"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "const f = () => [\n  1,\n  2\n];\n", ("f", 2, 5), id="bracket-depth",
        ),
        pytest.param(
            "const g = () => (\n  {a: 1}\n);\n", ("g", 2, 4), id="paren-depth",
        ),
        pytest.param(
            "const h = () =>\n  1 +\n  2;\n", ("h", 2, 4), id="trailing-operator",
        ),
        pytest.param(
            "const k = x => x + 1;\n", ("k", 2, 2), id="single-line",
        ),
    ],
)
def test_a_concise_arrow_body_that_spans_lines_closes_where_it_really_ends(body, expected):
    """שלושה מנגנוני המשכיות, וכל אחד עם מקרה משלו.

    ``parens`` לסוגריים עגולים, ``brackets`` למרובעים, ו-
    ``_UNFINISHED_EXPRESSION`` לשורה שנגמרת באופרטור. המרובעים נמדדו
    כחסרים: ``const f = () => [`` על ארבע שורות נסגר בשורה 4 בזמן
    שה-``]`` יושב ב-5, כי ``2`` הוא סוף ביטוי תקין ואין מי שיידע
    שהמערך עוד פתוח.
    """
    text = "<script>\n" + body + "</script>\n"

    found = [
        (row["name"], row["start"], row["end"])
        for row in extract_outline(text, "page.html")["symbols"]
        if row["name"] != "script"
    ]

    assert found == [expected]


@pytest.mark.parametrize(
    ("tail", "expected_end"),
    [
        pytest.param(".m();", 3, id="a-dot"),
        pytest.param("?.m();", 3, id="optional-chaining"),
        pytest.param("+ 1;", 3, id="a-plus"),
        pytest.param("- 1;", 3, id="a-minus"),
        pytest.param("* 2;", 3, id="a-star"),
        pytest.param("/ 2;", 3, id="a-slash"),
        pytest.param("&& y;", 3, id="and-and"),
        pytest.param("|| y;", 3, id="or-or"),
        pytest.param("?? y;", 3, id="nullish"),
        pytest.param("? 1 : 2;", 3, id="a-ternary"),
        pytest.param("(1);", 3, id="a-call"),
        pytest.param("[0];", 3, id="an-index"),
        pytest.param("`s`;", 3, id="a-tagged-template"),
        pytest.param("= 2;", 3, id="an-assignment"),
        pytest.param(".5;", 2, id="a-number-that-starts-with-a-dot"),
        pytest.param("++y;", 2, id="an-increment"),
        pytest.param("--y;", 2, id="a-decrement"),
        pytest.param("y;", 2, id="an-identifier"),
        pytest.param("1;", 2, id="a-number"),
        pytest.param("!y;", 2, id="a-negation"),
        pytest.param("~y;", 2, id="a-bitwise-not"),
        pytest.param(", w = 1;", 2, id="a-comma"),
        pytest.param("const w = 1;", 2, id="a-declaration"),
        pytest.param("function h() {}", 2, id="a-function"),
    ],
)
def test_a_concise_arrow_body_follows_the_next_line_only_when_the_grammar_says_so(
    tail, expected_end
):
    """המנגנון הרביעי: המשכיות שמסומנת בתחילת השורה הבאה.

    שלושת המנגנונים האחרים מסתכלים על סוף השורה הנוכחית, וזה מסתכל על
    תחילת הבאה. שרשור מתודות הוא הצורה שדורשת אותו — ``const f = () =>``
    ``x`` ואז ``.m()`` בשורה נפרדת — ובלעדיו הגוף נסגר בשורה הראשונה,
    כי ``x`` הוא מזהה ותקין כסוף ביטוי.

    **הקבוצה נמדדה ב-Node 22.22.2 ברמת הפרסינג**, דרך ``String(f)``
    שמחזיר את טקסט המקור של החץ כפי שנפרס: אם הוא כולל את הזנב, הגוף
    בלע אותו.

    **וארבעת החריגים כאן הם העיקר.** ``.5`` הוא ליטרל מספרי, ולכן
    נקודה שאחריה ספרה **מסיימת** — כלל שהיה עוצר על ``.`` בלי תנאי היה
    שוגה עליו. ``++``/``--`` מסיימים אף ש-``+``/``-`` ממשיכים. ו-``,``
    מסיים כאן אף שבביטוי רגיל הוא אופרטור, כי כל חץ ממתין הגיע מהצהרת
    ``const``/``let``/``var`` ושם הפסיק מפריד בין מוצהרים — נמדד:
    ``const f = () => a, w = 1`` נותן ל-``f`` את הגוף ``a`` בדיוק.
    ארבעתם כאן כפרמטרים שליליים, כי בלעדיהם הטבלה נראית פשוטה יותר
    ממה שהיא.
    """
    text = f"<script>\nconst f = () => x\n{tail}\n</script>\n"

    found = [
        (row["name"], row["start"], row["end"])
        for row in extract_outline(text, "page.html")["symbols"]
        if row["name"] == "f"
    ]

    assert found == [("f", 2, expected_end)]


def test_a_method_chain_after_a_concise_arrow_gets_the_whole_range():
    """המקרה שהוליד את המנגנון, בצורה שלמה ועם שכן שאסור לו לזוז.

    שרשור מתודות על כמה שורות הוא כתיב נפוץ לגמרי, וכאן הוא היה מקבל
    ``end`` בשורה הראשונה — כלומר צרכן שהזין את הטווח ל-``lines=`` היה
    מקבל שורה אחת מתוך שלוש. **וההגדרה שאחריו חייבת להישאר במקומה**,
    כי הכשל האמיתי של סגירה מאוחרת מדי הוא בליעת מה שבא אחרי.
    """
    text = (
        "<script>\n"
        "const h = () => list\n"
        "  .map(x => x)\n"
        "  .filter(Boolean);\n"
        "function after() {}\n"
        "</script>\n"
    )

    found = [
        (row["name"], row["start"], row["end"])
        for row in extract_outline(text, "page.html")["symbols"]
        if row["name"] != "script"
    ]

    assert found == [("h", 2, 4), ("after", 5, 5)]


def test_the_lookahead_at_a_line_break_remembers_what_it_already_scanned():
    """הקורא-קדימה חייב זיכרון, ובלעדיו הוא ריבועי — נמדד.

    הוא נקרא בכל ירידת שורה שיש בה חץ ממתין. רצף ארוך של הערות או שורות
    ריקות אחרי ``=>`` פירושו שכל ירידת שורה סורקת מחדש את שאר הרצף:
    **פי ארבע לכל הכפלה (3.97, 3.93), ו-8.9 שניות על 8,000 שורות** מול
    0.011 שניות עם הזיכרון — פי 809.

    זו בדיוק הצורה של הריבועיות שכבר נמדדה כאן פעם אחת, רק מהצד השני:
    אז הסריקה החוזרת הייתה אחורה מ-``body_from``, וכאן היא קדימה. הסף
    רחב בכוונה ומפריד בין לינארי לריבועי.
    """
    text = "<script>\nconst f = () =>\n" + "// filler comment line\n" * 16_000 + "1;\n</script>\n"

    started = time.perf_counter()
    symbols = extract_outline(text, "page.html")["symbols"]
    elapsed = time.perf_counter() - started

    assert [row["name"] for row in symbols] == ["script", "f"]
    assert elapsed < 2.0, f"{elapsed:.2f} שניות על {len(text) / 1000:.0f}KB"


def test_the_css_inside_a_style_block_with_an_id_carries_the_prefix():
    """אותו מודל שנקבע ל-JavaScript, בלי סטייה.

    בלוק בלי ``id`` ← שמות שטוחים; בלוק עם ``id`` ← התחילית נושאת מידע
    אמיתי, בדיוק כמו ``script#x.initColors``. נמדד: אף אחד מהסלקטורים
    בששת בלוקי ה-``<style id=>`` בתבניות אינו מתחיל בנקודה, ולכן צורת
    ``style#x..card`` היא אפשרית אך אינה קיימת — והשם הוא תווית
    ל-``symbol=``, לא מבנה שנפרס.
    """
    text = '<style id="theme">\n:root {\n  --primary: red;\n}\n</style>\n'

    assert [row["name"] for row in extract_outline(text, "page.html")["symbols"]] == [
        "style#theme",
        "style#theme.:root",
    ]


def test_a_style_tag_written_inside_a_javascript_string_is_not_a_style_block():
    """``<style>`` בתוך גוף ``<script>`` הוא טקסט, לא אלמנט.

    **זה מקרה אמיתי בקורפוס ולא סינתטי**, והוא נתפס על ידי מונה התפר:
    ``admin_observability.html`` בונה מסמך להדפסה בתוך template literal,
    ובו ``<style>`` עם שלושה כללים. סורק שמזהה אותו כאלמנט מדווח שלושה
    סימבולים שאינם CSS של העמוד הזה בכלל.

    **אומת ב-Chromium 141.0.7390.37, ולא נכתב מהזיכרון:**
    ``document.querySelectorAll("style").length`` הוא 0 כאן — וגם בתוך
    הערת HTML, ``<textarea>`` ו-``<title>``. במסמך שמכיל את שני המקרים
    יחד חל רק הכלל שמחוץ למחרוזת.
    """
    text = (
        "<style>\n.real {\n  color: red;\n}\n</style>\n"
        "<script>\n"
        "  const html = `\n"
        "    <style>\n"
        "      body { font-family: sans-serif }\n"
        "      h1 { border-bottom: 1px solid #ccc }\n"
        "    </style>`;\n"
        "</script>\n"
    )

    names = [row["name"] for row in extract_outline(text, "page.html")["symbols"]]

    assert names == ["style", ".real", "script"]


def test_a_tag_named_inside_a_jinja_comment_does_not_hide_the_style_after_it():
    """``<title>`` שמוזכר בהערת Jinja אינו תגית: Jinja מוחק את ההערה לפני שהדפדפן רואה את הדף (``_JINJA_COMMENT``).

    כך נשבר המונה על ``index.html``: ההערה בראש ``extra_head`` מזכירה את ה-``<title>`` של הלשונית, והמונה ראה בזה גוף RAWTEXT עד סוף הקובץ. כאן המונה והסורק מסכימים על הבלוק שאחרי ההערה.
    """
    text = "{# ה-``<title>`` של הלשונית #}\n<style>\n.real {\n  color: red;\n}\n</style>\n"

    assert [len(_structural_blocks(body)) for body in _style_bodies(text)] == [1]
    assert [row["name"] for row in _inside(text, "style")] == [".real"]

def test_the_seam_counter_can_actually_fail():
    """מונה שאינו מסוגל להפיל מימוש שגוי אינו ראיה.

    כאן ה"מימוש השגוי" הוא בדיוק זה שכן היה: רג'קס על הטקסט הגולמי,
    בלי לנטרל את גוף ה-``<script>``. הוא מוצא בלוק ``<style>`` שאינו
    אלמנט, והמונה חייב לצאת שונה מהמונה הנכון.
    """
    text = (
        "<style>\n.real {\n  color: red;\n}\n</style>\n"
        "<script>\n  const html = `<style>body { color: red }</style>`;\n</script>\n"
    )

    correct = sum(len(_structural_blocks(body)) for body in _style_bodies(text))
    naive = 0
    for found in _STYLE_OPENING.finditer(text):
        closing = re.search(r"</style", text[found.end():], re.IGNORECASE)
        stop = (found.end() + closing.start()) if closing else len(text)
        naive += len(_structural_blocks(text[found.end():stop]))

    assert correct == 1
    assert naive == 2, "המונה הנאיבי אינו שונה — כלומר הבדיקה אינה ראיה"
    assert len(_inside(text, "style")) == correct


def test_a_real_css_file_goes_through_the_tool_paginated_and_within_budget():
    """הצרכן נוגע בזה דרך ``codekeeper_get_repo_file``, ולא דרך החילוץ.

    שם יש עימוד ותקציב בתים שאינם בסורק בכלל. הקובץ נבחר כצפוף
    בקורפוס — **נגזר ולא נקוב בשם**, כי טסט שנוקב בשם קובץ ומדלג
    בהיעדרו הופך לירוק ברגע שהקובץ מקבל שם אחר. עמוד ברירת המחדל שלו
    חייב לחזור מלא, בלי לחרוג מהתקציב, ובלי חורים בין העמודים.
    """
    import json

    path, mapped = _densest_css_file()
    text = path.read_text(encoding="utf-8")
    backend = _backend(text)

    first = repo_handlers.get_repo_file(
        backend, repo="r", path=path.name, outline=True
    )

    assert first["status"] == "outline"
    assert first["total"] == len(mapped["symbols"])
    assert len(first["symbols"]) == repo_handlers.OUTLINE_PER_PAGE_DEFAULT

    serialized = json.dumps(first["symbols"], ensure_ascii=False).encode("utf-8")

    assert len(serialized) <= answer_size.OUTPUT_BYTE_BUDGET

    pages = -(-first["total"] // repo_handlers.OUTLINE_PER_PAGE_DEFAULT)
    walked = []
    for page in range(1, pages + 1):
        walked += repo_handlers.get_repo_file(
            backend, repo="r", path=path.name, outline=True, page=page
        )["symbols"]

    assert len(walked) == first["total"]


def test_a_widest_page_of_a_real_css_file_still_fits_the_budget():
    """התקרה הגדולה, על הקובץ הצפוף בקורפוס.

    השם הארוך ביותר בקורפוס הוא 774 בתים ויושב באותו קובץ, ולכן זה
    המקום שבו ``per_page`` המקסימלי הוא הסיכון האמיתי — האורך, לא
    ספירת הסימבולים. הקובץ **נגזר** מהקורפוס ולא נקוב בשם.
    """
    import json

    path, _mapped = _densest_css_file()

    out = repo_handlers.get_repo_file(
        _backend(path.read_text(encoding="utf-8")),
        repo="r",
        path=path.name,
        outline=True,
        per_page=repo_handlers.OUTLINE_PER_PAGE_MAX,
    )

    assert out["status"] == "outline"
    serialized = json.dumps(out["symbols"], ensure_ascii=False).encode("utf-8")
    assert len(serialized) <= answer_size.OUTPUT_BYTE_BUDGET


@pytest.mark.parametrize(
    ("label", "text"),
    [
        pytest.param("whitespace", " " * 40_000 + ".a {\n}\n", id="whitespace"),
        pytest.param("comments", "/* x */" * 8_000 + ".a {\n}\n", id="comments"),
        pytest.param("braces", "{" * 20_000, id="braces"),
        pytest.param("url", "url(" * 20_000, id="unclosed-url"),
    ],
)
def test_a_pathological_input_stays_linear(label, text):
    """הרג'קסים בסורק נמדדים על קלט פתולוגי ולא מונחים.

    ``\\s+`` בנרמול השם הוא החשוד היחיד כאן, ורצף ארוך של רווחים הוא
    בדיוק הקלט שמפעיל אותו. הסף רחב בכוונה — הוא מפריד בין לינארי לבין
    התנהגות ריבועית, ולא מודד ביצועים.
    """
    started = time.perf_counter()
    result = _css(text)
    elapsed = time.perf_counter() - started

    assert result["status"] == "ok"
    assert elapsed < 2.0, f"{label}: {elapsed:.2f} שניות"


#: פי כמה מותר לזמן הסריקה לגדול כשהקלט גדל פי ארבעה, בטסט של בלוקי
#: ה-``<style>``. סריקה לינארית גדלה בערך פי ארבעה, וחיפוש שמתעלם מ-``stop``
#: גדל הרבה יותר, ולכן הסף באמצע. נמדד ב-12.10.2026 באותה מדידה שהטסט עושה,
#: על Python 3.11 — עם coverage ובלי, וגם בעומס: ארבע הרצות במקביל ועוד שני
#: תהליכים שמתחרים על המעבד, או חוט רקע באותו תהליך — ועל 3.12 בלי coverage,
#: כמו המסלול שלו ב-CI. בקוד של היום: פי 3.4–4.9. וכשהחיפוש מתעלם מ-``stop``
#: (ב-``read_blocks`` וב-``_jinja_span``, כמו לפני החסימה): פי 12.3–17.0. את
#: הקצה התחתון נותן coverage: הוא מאט את הסריקה בפייתון, ולא את ``str.find``
#: שבתוך הסריקה הריבועית.
_STYLE_BLOCKS_GROWTH_LIMIT = 8.0


@pytest.mark.parametrize(
    ("label", "unterminated"),
    [("comment", "/* open"), ("jinja-tag", "{% if x"), ("jinja-expression", "{{ x")],
    ids=["unclosed-comment", "unclosed-jinja-tag", "unclosed-jinja-expression"],
)
def test_many_style_blocks_with_an_unterminated_region_stay_linear(label, unterminated):
    """חיפוש סוגר בלי גבול הופך לריבועי כשהקורא הוא ``html.py``.

    בקובץ ``.css`` שלם הוא עולה סריקה אחת עד סוף הקובץ ונגמר. אבל
    ``html.py`` קורא ל-``read_blocks`` **פעם אחת לכל בלוק** ``<style>``,
    עם ``start`` ו-``stop`` של אותו בלוק — וחיפוש שמתעלם מ-``stop`` סורק
    בכל קריאה את כל שאר הקובץ. **וזה הטסט היחיד שתופס את החסימה הזאת**,
    כי הפלט זהה איתה ובלעדיה — ההבדל הוא בזמן בלבד.

    **הטסט משווה זמן לזמן, ולא לתקרה בשניות.** הוא מריץ את אותה סריקה על
    רבע מהקלט ועל כולו, ובודק שהזמן גדל פחות מ-``_STYLE_BLOCKS_GROWTH_LIMIT``.
    תקרה בשניות, שהייתה כאן עד 12.10.2026, נכשלה ב-CI על קוד תקין: היא
    כוילה בלי coverage, והמסלול שמודד coverage מאט את הסריקה פי ארבעה
    בערך, על מחשבים שהמהירות שלהם משתנה. מחשב איטי ו-coverage מאטים את
    שתי המדידות באותה מידה, ולכן היחס ביניהן לא זז.

    ושני דברים שומרים על היחס מרעש. **זמן המעבד של החוט**
    (``time.thread_time``), ולא זמן השעון: הוא לא סופר את הזמן שבו התהליך
    חיכה למעבד או לחוט אחר. ו**שלושה סבבים לסירוגין**, עם הזמן הקצר ביותר
    לכל גודל, כדי שהאטה רגעית לא תיפול רק על אחד הגדלים.
    """
    # **הבלוק ריק מכללי CSS בכוונה, וזה לא קוסמטיקה.** העבודה
    # הריבועית גדלה עם **מספר הבלוקים**, ולכן צריך כמה שיותר; אבל כל
    # כלל בתוך בלוק הוא שורה נוספת, ומעל ``_ceiling.MAX_SYMBOLS`` שורות
    # התקרה יורה והטסט מודד אותה במקום את הלינאריות. בלוק בלי כללים נותן
    # שורה אחת — התווית — ולכן אפשר גם המון בלוקים וגם להישאר מתחת לתקרה.
    block = f"<style>{unterminated}\n</style>\n"
    count = 1_000_000 // len(block)
    texts = (block * (count // 4), block * count)

    fastest = [float("inf"), float("inf")]
    for _ in range(3):
        for slot, text in enumerate(texts):
            started = time.thread_time()
            result = extract_outline(text, "page.html")
            fastest[slot] = min(fastest[slot], time.thread_time() - started)
            assert result["status"] == "ok"

    quarter, full = fastest
    growth = full / quarter
    assert growth < _STYLE_BLOCKS_GROWTH_LIMIT, (
        f"{label}: הזמן גדל פי {growth:.1f} כשהקלט גדל פי 4 "
        f"(רבע: {quarter:.3f}, מלא: {full:.3f} שניות מעבד)"
    )


def test_a_block_without_a_name_is_not_a_symbol():
    """שם ריק אינו מזהה, ולכן בלוק בלי prelude מושמט ולא מדווח.

    זה אינו קיים ב-CSS תקין — נמדד אפס בקורפוס — אבל בקלט פגום הוא
    אפשרי, ושם דיווח היה גרוע מהשמטה: ``symbol=`` לא ימצא שם ריק, והוא
    תופס מקום בעמוד בלי לומר דבר. **וההשמטה אינה מזיזה את מה שאחריו.**
    """
    text = "{\n  color: red;\n}\n.after {\n  color: red;\n}\n"

    rows = [(row["name"], row["start"], row["end"]) for row in _css(text)["symbols"]]

    assert rows == [(".after", 4, 6)]


def test_a_block_that_is_never_closed_is_reported_to_the_last_line():
    """התשובה הכנה על קובץ באמצע עריכה: הבלוק באמת לא נסגר.

    ערוץ הכשל הוא ערך ההחזרה ולא חריגה, ולכן זה ``status: ok`` עם מפה
    חלקית — בדיוק מה שדפדפן עושה, ובדיוק מה שסורק ה-HTML עושה לתגית
    שלא נסגרה.
    """
    result = _css(".a {\n  color: red;\n")

    assert result["status"] == "ok"
    assert [(row["name"], row["start"], row["end"]) for row in result["symbols"]] == [
        (".a", 1, 3)
    ]


# ---------------------------------------------------------------------------
# RST — הכותרות כתוכן עניינים, והתוויות כיעדים
#
# ``.rst`` אינו כמו שאר השפות כאן, וההבדל נמדד: הוא **דליל**. הקובץ הגדול
# בקורפוס הוא 2,869 שורות ותשעה סימבולים בלבד — כמעט כולו ``list-table``
# אחת — והצפוף שבהם הוא 38. כלומר אף קובץ אינו חוצה את עמוד ברירת המחדל,
# והעמוד הגדול הוא 4,760 בתים מול תקציב של 256,000. ``page_too_large`` אינו
# ניתן להגעה כאן, וזה נכתב מראש כדי שלא ייראה כהפתעה.
# ---------------------------------------------------------------------------

_DOCS = _REPO_ROOT / "docs"


def _rst(text, **kw):
    return extract_outline(text, "page.rst", **kw)


def _rst_files():
    """כל קובצי ה-RST בריפו. **תיקייה שקיימת וריקה היא כישלון, לא דילוג.**"""
    if not _DOCS.is_dir():  # pragma: no cover - הריפו תמיד מכיל אותה
        pytest.skip(f"{_DOCS} אינה קיימת")

    found = sorted(_DOCS.rglob("*.rst"))

    assert found, f"{_DOCS} קיימת אך אין בה RST"

    return found


#: תווי הפיסוק שיכולים לשמש כקו כותרת ב-RST — כל 32 תווי ה-ASCII שאינם
#: אלפאנומריים. **נכתב כאן ואינו מיובא מ-``services.rst_parser``**, מאותו
#: נימוק שכתוב ב-``.. warning::`` של ``_structural_blocks``: אורקל שגוזר את
#: הציפייה מאותו מקור שהוא בודק הוא טאוטולוגי.
_RST_PUNCTUATION = frozenset(c for c in map(chr, range(0x21, 0x7F)) if not c.isalnum())


def _rst_is_line(stripped):
    return bool(stripped) and stripped[0] in _RST_PUNCTUATION and all(
        c == stripped[0] for c in stripped
    )


def _rst_heading_starts(lines):
    """שורות הפתיחה של כל הכותרות בקובץ, לפי צורת הטקסט בלבד.

    **אורקל שנכתב כאן בנפרד, ואינו קורא לפארסר ואינו מייבא ממנו.** הוא
    מכיר שתי צורות — טקסט ואחריו קו, וקו/טקסט/אותו קו בדיוק — ומחזיר את
    השורה שבה הכותרת **מתחילה**: שורת ה-overline כשיש אחד, ושורת הטקסט
    כשאין. זו בדיוק ההבחנה שהסורק עושה בין ``heading_line`` ל-``title_line``,
    והיא נבדקת כאן מהטקסט ולא מהפלט.

    הוא **אינו** מודל את כלל האורך המלא של docutils ואת קדימות התבניות של
    ``Body`` — אלה מקובעים ב-``tests/test_rst_parser.py``, ביחידה שבה הם
    חיים. כאן נבדק **המיפוי**: שכל כותרת שהצורה מזהה מופיעה במפה, ושהיא
    מופיעה בשורה הנכונה.
    """
    starts, index, total = [], 0, len(lines)
    while index < total:
        current = lines[index]
        if not current.strip() or current[:1] in (" ", "\t"):
            index += 1
            continue
        top = current.rstrip()
        if _rst_is_line(top) and index + 2 < total:
            middle, bottom = lines[index + 1], lines[index + 2].rstrip()
            if middle.strip() and bottom == top and not _rst_is_line(middle.rstrip()):
                starts.append(index + 1)
                index += 3
                continue
        if not _rst_is_line(top) and index + 1 < total:
            bottom = lines[index + 1].rstrip()
            if _rst_is_line(bottom) and lines[index + 1][:1] not in (" ", "\t"):
                if len(top) <= len(bottom) or len(bottom) >= 4:
                    starts.append(index + 1)
                    index += 2
                    continue
        index += 1
    return starts


def _rst_label_lines(lines):
    """שורות ה-``.. _label:`` בקובץ, ושמן — נגזר מהטקסט ולא מהמפה.

    נוסח בנפרד ובצורה אחרת מזו שבמימוש: פיצול ידני במקום רג'קס אחד, כדי
    שטעות בתבנית לא תעבור את שני הצדדים באותה צורה.
    """
    found = {}
    for number, raw in enumerate(lines, 1):
        if not raw.startswith(".."):
            continue
        rest = raw[2:]
        if rest[:1] not in (" ", "\t"):
            continue
        rest = rest.lstrip(" \t")
        if not rest.startswith("_") or rest.startswith("__"):
            continue
        body = rest[1:].rstrip()
        if not body.endswith(":") or body[:1] in (" ",):
            continue
        name = body[:-1]
        if not name or ":" in name:
            continue
        found[number] = "_" + name
    return found


class TestRstHeadingsAreMappedOnEveryFile:
    """המונים, על **כל** קובצי ה-RST ולא על אחד.

    זה החור שנתן לבאגים של PR 1 לשרוד: מונה תקין שרץ על קובץ אחד היה ירוק
    בזמן שהבאג ישב באחרים.
    """

    def test_every_heading_the_shape_finds_is_in_the_map_at_the_right_line(self):
        """אורקל השורה — זה המונה שתפס את CRIT-001 ב-PR 1.2."""
        checked = 0
        for path in _rst_files():
            text = path.read_text(encoding="utf-8", errors="replace")
            lines = text.split("\n")
            mapped = {
                row["start"]
                for row in _rst(text)["symbols"]
                if not row["name"].startswith("_")
            }
            expected = set(_rst_heading_starts(lines))

            assert mapped == expected, (
                f"{path.name}: רק במפה {sorted(mapped - expected)[:3]}, "
                f"רק באורקל {sorted(expected - mapped)[:3]}"
            )
            checked += len(expected)

        assert checked > 1000, f"האורקל מצא רק {checked} כותרות — חשוד מדי"

    def test_the_reported_line_carries_the_reported_title(self):
        """``start`` מצביע על שורה שנושאת את הכותרת, או על ה-overline שלה.

        **הבדיקה היא שהטקסט בשורה הוא סופית של השם, ולא שהשם נפרס בנקודה.**
        ההבחנה הזאת נמדדה ואינה סטייל: **90 מתוך 1,337 הכותרות בקורפוס
        מכילות נקודה בעצמן**, ב-55 קבצים — כמעט כולם עמודי autodoc עם
        כותרות כמו ``chatops.permissions module``. גרסה ראשונה של הטסט
        לקחה "את מה שאחרי הנקודה האחרונה" ונפלה עליהן, ובצדק: **השם המנוקד
        הוא תווית ל-``symbol=`` ואינו מבנה שאפשר לפרק חזרה.** מי שמפרק
        אותו חוזר לאותה הנחה שגויה.
        """
        for path in _rst_files():
            text = path.read_text(encoding="utf-8", errors="replace")
            lines = text.split("\n")
            for row in _rst(text)["symbols"]:
                if row["name"].startswith("_"):
                    continue
                here = lines[row["start"] - 1].strip()
                below = lines[row["start"]].strip() if row["start"] < len(lines) else ""

                assert row["name"].endswith(here) or row["name"].endswith(below), (
                    f"{path.name}:{row['start']} — השם {row['name']!r} "
                    f"אינו נגמר בטקסט של השורה ולא בזה שאחריה"
                )

    def test_the_ranges_form_a_tree_and_never_cross(self):
        """כל שני טווחים הם או זרים או מוכלים — תוכן עניינים הוא עץ.

        **טענה על מבנה ולא שחזור של חישוב**, ולכן היא אינה טאוטולוגית:
        באג ב-``end_line`` שיגרום לשני סעיפים להיחתך זה בזה ייתפס כאן, וגם
        באג שיקבע רמה שגויה לאח. ובכוונה **לא** דרך פירוק השם — ראו הטסט
        שמעליו.
        """
        for path in _rst_files():
            text = path.read_text(encoding="utf-8", errors="replace")
            rows = sorted(
                (row["start"], row["end"], row["name"])
                for row in _rst(text)["symbols"]
                if not row["name"].startswith("_")
            )
            for index, (start, end, name) in enumerate(rows):
                assert start <= end, f"{path.name}: {name} הפוך"
                for other_start, other_end, other in rows[index + 1 :]:
                    if other_start > end:
                        break
                    assert other_end <= end, (
                        f"{path.name}: {name} ({start}-{end}) חותך את "
                        f"{other} ({other_start}-{other_end})"
                    )

    def test_a_title_that_contains_a_dot_keeps_it(self):
        """הממצא, מקובע: הנקודה בשם אינה מפריד בלעדי.

        **נמדד: 90 כותרות ב-55 קבצים מכילות נקודה**, ורובן עמודי autodoc.
        כלומר ``a.b.c`` יכול להיות "סעיף ``c`` תחת ``a.b``" או "סעיף
        ``b.c`` תחת ``a``", ואי אפשר להכריע מהשם לבדו. זו התנהגות מוצהרת
        ולא באג — מאותו נימוק שבגללו ``style#theme..foo`` אפשרי ב-HTML:
        השם הוא תווית ל-``symbol=``, וההשתייכות נקראת **מטווח השורות**.

        הטסט נגזר מהקורפוס ואינו נוקב בשם קובץ.
        """
        with_dot = [
            (path, row)
            for path in _rst_files()
            for row in _rst(path.read_text(encoding="utf-8", errors="replace"))["symbols"]
            if not row["name"].startswith("_")
            and "." in path.read_text(encoding="utf-8", errors="replace").split("\n")[
                row["start"] - 1
            ]
        ]

        assert with_dot, "אין בקורפוס כותרת עם נקודה — הטסט מאבד את מה שהוא בודק"

        path, row = with_dot[0]
        line = path.read_text(encoding="utf-8", errors="replace").split("\n")[
            row["start"] - 1
        ].strip()

        assert row["name"].endswith(line)
        assert "." in line, line

    def test_the_independent_counter_can_actually_fail(self):
        """מונה שאינו מסוגל להפיל מימוש שגוי אינו ראיה.

        שני קלטים שבהם האורקל **חייב** לחלוק על מפה שגויה: כותרת עם
        overline, שבה ``title_line`` ו-``heading_line`` נבדלים, וכותרת
        שהקו שמתחתיה קצר מ-4 ולכן אינה כותרת.
        """
        overlined = "======\nכותרת\n======\n\nגוף\n"

        assert _rst_heading_starts(overlined.split("\n")) == [1]
        assert [r["start"] for r in _rst(overlined)["symbols"]] == [1]

        too_short = "כותרת ארוכה\n===\n\nגוף\n"

        assert _rst_heading_starts(too_short.split("\n")) == []
        assert _rst(too_short)["symbols"] == []


class TestRstLabelTargets:
    """יעדי ``.. _label:`` — מה ש-``:ref:`` מצביע אליו."""

    # ---- יעד חיצוני: הבלוק נמשך על שורה מוזחת ----
    #
    # ``parse_target`` שב-docutils מחזיר ``refuri`` על **כל** תוכן בבלוק,
    # בלי לבדוק שזה URI. לכן המבחן הוא "השורה הבאה מוזחת ולא ריקה" ולא
    # "נראית כמו URI" — הצורה השנייה הייתה מפספסת בדיוק את אותו יעד.

    @pytest.mark.parametrize(
        "continuation",
        [
            pytest.param("   http://example.com", id="http-uri"),
            pytest.param("   mailto:a@b.c", id="mailto-uri"),
            pytest.param("\thttp://example.com", id="tab-indented"),
            pytest.param("   just some words", id="plain-prose"),
        ],
    )
    def test_a_target_whose_block_continues_is_external_and_not_in_the_map(
        self, continuation
    ):
        """יעד חיצוני אינו יעד של ``:ref:``, ולכן אינו במפה.

        ``.. _site:`` ואחריו שורה מוזחת הוא יעד חיצוני — נמדד ב-docutils
        שהוא מקבל ``refuri`` בכל ארבע הצורות כאן, כולל זו שבה ה"URI" הוא
        פרוזה רגילה. סוכן שמחפש עוגן שבור וימצא אותו במפה יישלח למקום
        שאין בו עוגן.

        הצורה שבה ה-URI באותה שורה נחסמת ממילא בעיגון לסוף השורה, ויש לה
        כיסוי נפרד; כאן נבדקת הצורה שבה הוא בשורה הבאה.
        """
        out = _rst(f".. _site:\n{continuation}\n\nגוף\n")

        assert [row for row in out["symbols"] if row["name"].startswith("_")] == []

    def test_a_heading_whose_text_starts_with_an_underscore_is_not_a_label(self):
        """ההבחנה שהתיעוד מלמד נגזרת מהטווח, ולא מצורת השם.

        כותרת יכולה להתחיל בקו תחתון — בעמודי autodoc זה שכיח — ואז השם
        שלה נראה בדיוק כמו שם של תווית. ההבדל היחיד שמחזיק הוא הטווח:
        לתווית ``start`` שווה ל-``end``, ולכותרת יש טווח. בקורפוס אין
        היום כותרת כזאת, ולכן זו מחלקת קלט שהקורפוס אינו מכסה.
        """
        rows = _rst("_foo\n====\n\nגוף\n\n.. _real:\n\nעוד\n")["symbols"]
        by_name = {row["name"]: (row["start"], row["end"]) for row in rows}

        assert by_name["_foo"][0] < by_name["_foo"][1], "כותרת נושאת טווח"
        assert by_name["_real"][0] == by_name["_real"][1], "תווית היא שורה אחת"

    def test_a_label_as_the_document_s_last_byte_does_not_crash_the_scan(self):
        """הקלט היחיד שמפעיל את שומר הגבול ב-``document.lines[number]``.

        **וזה הטסט שהיה חסר, אחרי שהראשון שכתבתי לא נגע בשומר בכלל.**
        השומר נגיש רק כש-``number`` שווה לאורך ``document.lines`` — כלומר
        כשהתווית היא האיבר האחרון ואין בקובץ שורה חדשה בסופו בכלל. נמדד:
        על ``".. _site:"`` יש שורה אחת, ``number`` הוא 1, ולכן
        ``number < len(...)`` שקרי והמוצא הוא המחרוזת הריקה. ובלי השומר
        אותו קלט זורק ``IndexError``.

        כל צורה אחרת משאירה לפחות שני איברים: ``".. _site:\n"`` משאיר
        איבר ריק סופי, ושתי צורות ההמשך המוזח נותנות ``1 < 2``. כלומר
        אף אחת מהן לא הייתה מבחינה בהסרת השומר, וזה מה שמעבר האימות
        היריב תפס.

        המוטציה שמפילה: להחליף את השומר ב-``document.lines[number]`` בלי
        התנאי.
        """
        labels = [row for row in _rst(".. _site:")["symbols"]
                  if row["name"].startswith("_")]

        assert labels, "תווית שהיא הבית האחרון בקובץ היא יעד פנימי תקין"
        assert [(row["name"], row["start"], row["end"]) for row in labels] == [("_site", 1, 1)]

    def test_an_indented_continuation_that_is_the_last_line_still_ends_the_block(self):
        """הגבול: ההמשך המוזח הוא השורה האחרונה, ואין אחריה שורה ריקה.

        ארבעת המקרים שלמעלה נגמרים ב-``\\n\\nגוף\\n``, ולכן אף אחד מהם
        אינו נוגע בענף שבו ``number`` הוא השורה שלפני האחרונה. הקריאה
        ``document.lines[number]`` חסומה בגבול, וזה מה שמקבע שהחסימה אינה
        מחזירה בטעות מחרוזת ריקה על ההמשך עצמו.
        """
        for text in (".. _site:\n   http://example.com",
                     ".. _site:\n   http://example.com\n"):
            labels = [row for row in _rst(text)["symbols"] if row["name"].startswith("_")]

            assert labels == [], text

    @pytest.mark.parametrize(
        "text,why",
        [
            pytest.param(".. _site:\n\nגוף\n", "שורה ריקה מסיימת את הבלוק", id="blank-after"),
            pytest.param(".. _site:\n", "סוף קובץ", id="end-of-file"),
            pytest.param(".. _site:\nפסקה\n", "שורה לא מוזחת", id="flush-left-after"),
            pytest.param(".. _a:\n.. _b:\n\nגוף\n", "תווית היא explicit markup", id="two-targets"),
            pytest.param(
                ".. _site:\n\n   http://example.com\n\nגוף\n",
                "שורה ריקה לפני המוזחת",
                id="blank-then-indented",
            ),
        ],
    )
    def test_a_target_whose_block_ends_stays_internal(self, text, why):
        """הבקרה, ובה חמש צורות — כדי שהתיקון לא יחסום יעד פנימי תקין.

        כל החמש נמדדו ב-docutils כיעד **פנימי**, ולכן כולן חייבות להישאר
        במפה. השורה הריקה שלפני המוזחת היא המקרה החד: היא מסיימת את הבלוק,
        ולכן ה-URI שאחריה אינו חלק מהיעד.
        """
        labels = [row for row in _rst(text)["symbols"] if row["name"].startswith("_")]

        assert labels, why
        assert all(row["start"] == row["end"] for row in labels)

    def test_every_label_in_the_repo_is_a_one_line_symbol(self):
        total = 0
        for path in _rst_files():
            text = path.read_text(encoding="utf-8", errors="replace")
            expected = _rst_label_lines(text.split("\n"))
            mapped = {
                row["start"]: row["name"]
                for row in _rst(text)["symbols"]
                if row["name"].startswith("_")
            }

            assert mapped == expected, f"{path.name}: {mapped} מול {expected}"

            # **ושני חצאי ההבחנה, לא רק אחד.** ה-``.. warning::`` ב-
            # ``docs/mcp-server-retrieval.rst`` מלמד סוכן לזהות תווית בכך ש-``start``
            # שווה ל-``end`` ושלכותרת יש טווח. החצי הראשון נבדק כאן מאז
            # ומתמיד; החצי השני — שאף כותרת אינה ``start == end`` — הוא מה
            # שהופך את זה למבחן הבחנה, ובלעדיו ההבטחה אינה מוגנת. נמדד על
            # הקורפוס: אפס כותרות בטווח אפס, מול 29 תוויות.
            #
            # **והסיווג נלקח מ-``expected``, שנגזר מהטקסט הגולמי, ולא
            # מצורת השם.** גרסה ראשונה שאלה אם המקטע האחרון בשם מתחיל בקו
            # תחתון — וכותרת שהטקסט שלה מתחיל בקו תחתון הייתה נספרת שם
            # כתווית, ואז האסרשן היה נופל עליה מהסיבה הלא נכונה. נמדד:
            # ``_foo`` עם קו מתחתיה חוזרת בטווח 1-9 ומסווגת "תווית" לפי
            # השם. בקורפוס אין כותרת כזאת היום, ולכן זה היה פגם רדום.
            for row in _rst(text)["symbols"]:
                if row["start"] in expected:
                    assert row["start"] == row["end"], f"{path.name}: {row}"
                else:
                    assert row["start"] < row["end"], f"{path.name}: {row}"
            total += len(expected)

        assert total >= 20, f"האורקל מצא רק {total} תוויות — חשוד מדי"

    def test_an_indented_label_is_not_a_target(self):
        """תווית מוזחת יושבת בתוך בלוק, ואינה explicit markup.

        **וזה מקרה חי ולא סינתטי:** התווית המוזחת היחידה בקורפוס יושבת
        בתוך ``.. code-block:: rst`` בעמוד העוגנים היציבים, כלומר היא
        דוגמה בתוך בלוק ליטרלי. הטסט נגזר מהקורפוס ואינו נוקב בשם הקובץ.
        """
        indented = [
            path
            for path in _rst_files()
            if any(
                line.lstrip().startswith(".. _") and line[:1] in (" ", "\t")
                for line in path.read_text(encoding="utf-8", errors="replace").split("\n")
            )
        ]

        assert indented, "אין בקורפוס תווית מוזחת — הטסט מאבד את מה שהוא בודק"

        for path in indented:
            text = path.read_text(encoding="utf-8", errors="replace")
            names = {r["name"] for r in _rst(text)["symbols"]}
            for number, line in enumerate(text.split("\n"), 1):
                if not (line.lstrip().startswith(".. _") and line[:1] in (" ", "\t")):
                    continue
                inner = line.strip()[3:].rstrip().rstrip(":")

                assert "_" + inner not in names, f"{path.name}:{number} נכנס למפה"

    def test_an_external_target_is_not_a_ref_destination(self):
        """``.. _site: http://x`` הוא יעד חיצוני, ו-``:ref:`` אינו מגיע אליו.

        נמדד ב-docutils 0.23 שהצורה הזאת מקבלת ``refuri`` בזמן שהצורה
        הפנימית אינה. בקורפוס יש אפס כאלה, ולכן זו הגנה על ריפו אחר.
        """
        out = _rst(".. _site: http://example.com\n\nגוף\n")

        assert out["symbols"] == []

    def test_an_anonymous_target_has_no_name_to_point_at(self):
        """``.. __:`` הוא יעד אנונימי, ואין שם שאפשר להפנות אליו."""
        out = _rst(".. __:\n\nגוף\n")

        assert out["symbols"] == []

    def test_symbol_underscore_reaches_every_label_and_filters_by_substring(self):
        """ההבטחה שכתובה בתיאור הכלי, ולכן היא דורשת טסט.

        **והשם של הטסט הזה תוקן, כי הקודם טען מה שהקוד אינו עושה.** הוא
        נקרא "the labels and only them", והסינון במנתב הוא **בהכלה** ולא
        בתחילית — כלומר כל כותרת שיש בה קו תחתון חוזרת גם היא. הטסט הקודם
        בחר את הקובץ עם הכי הרבה תוויות ועבר במקרה, כי באותו קובץ אין
        כותרת כזאת. נמדד על הקורפוס: ``symbol="_"`` מחזיר 29 תוויות
        ו-133 שורות שאינן תוויות, ב-79 קבצים.

        לכן הטענות כאן הן שתיים, ושתיהן נגזרות מהתוצאה: **כל** תווית
        בקובץ נגישה דרך השאילתה, וכל שורה שחוזרת נושאת את המונח. הטענה
        השנייה היא מה שמפריד סינון אמיתי מסינון שאינו מסנן כלום.
        """
        path = max(
            _rst_files(),
            key=lambda p: len(
                _rst_label_lines(p.read_text(encoding="utf-8", errors="replace").split("\n"))
            ),
        )
        text = path.read_text(encoding="utf-8", errors="replace")
        expected_labels = _rst_label_lines(text.split("\n"))
        mapped = _rst(text)
        found = _rst(text, symbol="_")

        assert found["total"] > 0
        assert found["total"] < mapped["total"]
        # כל שורה שחוזרת נושאת את המונח — זה הסינון עצמו.
        for row in found["symbols"]:
            assert "_" in row["name"]
        # וכל תווית שיש בקובץ נגישה דרך השאילתה. האורקל נגזר מהטקסט הגולמי
        # ואינו מייבא מהמימוש.
        returned_labels = {
            (row["name"], row["start"]) for row in found["symbols"]
            if row["name"].startswith("_") and row["start"] == row["end"]
        }
        assert len(returned_labels) == len(expected_labels)

    def test_a_heading_with_an_underscore_also_answers_symbol_underscore(self):
        """הצד השני של אותה הבטחה, ובקובץ אמיתי מהקורפוס.

        עמוד autodoc נושא כותרת כמו ``services.backup\\_service module`` —
        הטקסט הגולמי, עם ה-escape של RST, לפי ההכרעה ש-``start`` מצביע
        לשורה בקובץ המקור. ולכן שני דברים שהתיאור אומר במפורש חייבים
        טסט: ``symbol="_"`` מחזיר גם אותה, ו-``symbol=`` בלי ה-escape
        **אינו** מוצא אותה.
        """
        pages = [
            p for p in _rst_files()
            if "\\_" in p.read_text(encoding="utf-8", errors="replace").split("\n")[0]
        ]
        assert pages, "אין בקורפוס עמוד autodoc עם escape בכותרת"
        text = pages[0].read_text(encoding="utf-8", errors="replace")
        heading = text.split("\n")[0].strip()

        assert heading in {row["name"] for row in _rst(text)["symbols"]}
        assert heading in {row["name"] for row in _rst(text, symbol="_")["symbols"]}
        # ובלי ה-escape — אפס. זה מה ש-WARN-005 תיעד, וזו התנהגות מוצהרת.
        assert _rst(text, symbol=heading.replace("\\_", "_"))["total"] == 0


class TestRstLineEndings:
    """סיומות שורה — מחלקת קלט שאין לה אף מופע בקורפוס.

    .. warning::

       כל 208 קובצי ה-RST בריפו הם LF, ולכן **אף אחד** מהמונים על הקורפוס
       אינו יכול לגלות כאן באג. זה בדיוק מה שהסתיר לולאה אינסופית שנעלה
       את לולאת האירועים: המונה הבלתי-תלוי, דיף האפס וההסכמה עם docutils
       על כל קובץ — כולם היו ירוקים. הטסטים כאן נגזרים מהמחלקה, לא מקובץ.
    """

    def test_a_crlf_file_maps_its_labels_and_not_only_its_headings(self):
        """הכותרות עבדו ב-CRLF והתוויות לא, וזו א-סימטריה שקטה.

        זיהוי הכותרת עושה ``rstrip`` בעצמו ולכן ה-``\r`` לא הפריע לו,
        אבל ``_LABEL`` נגמר ב-``:[ \t]*$`` — ו-``\r`` אינו ``[ \t]``
        ואינו newline עבור ``$``. התוצאה הייתה מפה עם עץ כותרות מלא
        ו**אפס** תוויות, בלי שום סימן בתשובה שמשהו דולג.

        **והטסט הזה עובר בזכות הנרמול ב-``parse_document``, לא בזכות
        שינוי ב-``_LABEL``** — ``\r\n`` ← ``\n`` בגבול הקלט מוחק את
        מחלקת ה-CRLF לשני הסימפטומים במקום אחד. ``rstrip("\r")`` ברג'קס
        נשקל ונדחה כשני טלאים על אותו שורש.
        """
        source = "כותרת\n=====\n\n.. _עוגן-שלי:\n\nגוף.\n"
        for ending, text in (("LF", source), ("CRLF", source.replace("\n", "\r\n"))):
            rows = _rst(text)
            names = [row["name"] for row in rows["symbols"]]
            assert names == ["כותרת", "_עוגן-שלי"], f"{ending}: {names!r}"
            labels = [row for row in rows["symbols"] if row["name"].startswith("_")]
            assert [(row["start"], row["end"]) for row in labels] == [(4, 4)], ending

    def test_a_crlf_file_reports_the_same_ranges_as_the_same_file_in_lf(self):
        """ולא רק אותם שמות — אותם **טווחים**.

        הנרמול מותר רק משום שהוא אינו משנה כמה שורות יש, ולכן זו הטענה
        שמקבעת אותו: אם מישהו יחליף אותו ב-``splitlines()``, שורה ריקה
        סופית תיעלם, כל ``end`` יזוז ב-1, והטענה תיפול.
        """
        source = "ראש\n===\n\nגוף\n\nתת\n---\n\nעוד\n"
        lf = _rst(source)["symbols"]
        crlf = _rst(source.replace("\n", "\r\n"))["symbols"]
        assert [(r["name"], r["start"], r["end"]) for r in lf] == [
            (r["name"], r["start"], r["end"]) for r in crlf
        ]


class TestRstThroughTheToolItself:
    """``claude-md-snippets/testing.md`` כלל 1 — הבדיקה עוברת דרך ממשק הצרכן."""

    def test_the_map_and_a_range_read_agree_on_where_a_section_lives(self):
        """המסלול השלם: מפה ← טווח. אם הם לא מסכימים, המפה חסרת ערך."""
        text = (
            "Doc\n===\n\nintro\n\nהתקנה\n------\n\nגוף ההתקנה\n\n"
            "דרישות\n~~~~~~\n\nגוף הדרישות\n"
        )
        backend = _backend(text)

        found = repo_handlers.get_repo_file(
            backend, repo="r", path="page.rst", outline=True, symbol="דרישות"
        )["symbols"][0]
        body = repo_handlers.get_repo_file(
            backend, repo="r", path="page.rst", lines=[found["start"], found["end"]]
        )["content"]

        assert found["name"] == "Doc.התקנה.דרישות"
        assert body.startswith("דרישות\n~~~~~~")
        assert "גוף הדרישות" in body
        assert "גוף ההתקנה" not in body

    def test_a_label_range_reads_back_the_label_line(self):
        text = "Doc\n===\n\n.. _my-anchor:\n\nסעיף\n-----\n\nגוף\n"
        backend = _backend(text)

        found = repo_handlers.get_repo_file(
            backend, repo="r", path="page.rst", outline=True, symbol="_my-anchor"
        )["symbols"][0]
        body = repo_handlers.get_repo_file(
            backend, repo="r", path="page.rst", lines=[found["start"], found["end"]]
        )["content"]

        assert body == ".. _my-anchor:"

    def test_a_file_with_no_headings_is_ok_and_not_no_outline(self):
        """קובץ בלי כותרות אינו כשל — הוא מפה ריקה, כמו CSS בלי כללים."""
        out = repo_handlers.get_repo_file(
            _backend("just prose\nand more prose\n"),
            repo="r",
            path="page.rst",
            outline=True,
        )

        assert out["status"] == "outline"
        assert out["total"] == 0
        assert out["symbols"] == []

    def test_the_densest_real_file_fits_the_first_page_and_the_byte_budget(self):
        """אף קובץ RST בריפו אינו חוצה את עמוד ברירת המחדל של המפה, והמפה כולה בתוך התקציב.

        **הטענה היא שמסלול העימוד אינו נגיש ב-RST** — וזו התנהגות שצריכה להיות ידועה
        מראש. יש לה היסטוריה, וההיסטוריה היא הסיבה שהיא חזרה לכאן:

        - **#3373:** הטענה נכתבה, עם המדידה "הצפוף בקורפוס הוא 38 סימבולים".
        - **#3502:** המדידה התיישנה בלי שאיש ידע — ``docs/mcp-server.rst`` עמד כבר על 99,
          והסעיף על ההעלאות העביר אותו את ``OUTLINE_PER_PAGE_DEFAULT`` (104). הטענה
          הוחלפה בבדיקה של העימוד עצמו דרך הכלי, על הקובץ שחצה, והעמוד המשיך לגדול
          עד 118.
        - **הפיצול של העמוד (2026-10-18):** ``docs/mcp-server.rst`` נעשה שער, ולצידו
          ``docs/mcp-server-state.rst`` ו-``docs/mcp-server-retrieval.rst``. אף קובץ RST
          כבר אינו חוצה את העמוד — נמדד באותו יום: הצפוף הוא
          ``docs/dev/sticky_notes_extending.rst``, עם 70 סימבולים. בדיקת העימוד נשארה
          בלי קובץ שמגיע אליה, ונפלה כמו שנכתבה ליפול: בהודעה שמבקשת להחזיר את
          הטענה. וזה מה שנעשה כאן.

        **העימוד עצמו נשאר בדוק**, על קלט שמגיע אליו בכל ריצה: פייתון סינתטי ב-
        ``test_paging_walks_forward_without_gaps_or_repeats``, וקובץ CSS אמיתי ב-
        ``test_a_real_css_file_goes_through_the_tool_paginated_and_within_budget``.
        קובץ RST שיחצה שוב את העמוד מפיל את הטסט הזה בשמו, וההחלטה חוזרת לשולחן:
        לפצל את הקובץ, או להחזיר לכאן את בדיקת העימוד דרך הכלי.
        """
        import json

        worst = 0
        for path in _rst_files():
            out = _rst(path.read_text(encoding="utf-8", errors="replace"))

            assert out["total"] <= repo_handlers.OUTLINE_PER_PAGE_DEFAULT, (
                f"{path.name} חוצה את עמוד ברירת המחדל ({out['total']} סימבולים) — "
                "העימוד נעשה נגיש ב-RST: פצלו את הקובץ, או החזירו לכאן את בדיקת "
                "העימוד דרך הכלי"
            )
            worst = max(worst, len(json.dumps(out["symbols"], ensure_ascii=False).encode()))

        assert worst < answer_size.OUTPUT_BYTE_BUDGET, worst
