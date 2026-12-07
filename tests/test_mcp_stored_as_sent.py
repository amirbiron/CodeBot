"""‏``stored_as_sent`` בכל כלי שכותב גוף — ושום תשובה או תיאור אינם נושאים עוד את
``content_changed``.

**השדה.** ``stored_as_sent`` אומר אם מה שנשמר זהה למה שהכלי התכוון לשמור: ``true`` — זהה;
``false`` — שונה, ולצידו ``content_diff``; ``null`` — הקריאה החוזרת נכשלה. השדה מופיע רק כשהקריאה
כתבה גוף. עד דצמבר 2026 שמו היה ``content_changed``, בקוטביות הפוכה — ולמה הוחלף, ב-docstring של
``handlers.STORED_AS_SENT``, הבעלים של השם.

**למה טסט משלו.** כל מצב כבר נבדק בכלים שלו — ``false`` ו-``null`` בארבעת כלי הקבצים ב-
``tests/test_mcp_content_sha256.py``, וביצירה ובעדכון של פתק ב-
``tests/test_mcp_notes_handlers.py`` וב-``tests/test_mcp_note_answer_shape.py``. מה שאף אחד מהם
אינו רואה הוא **הכלי שאינו ברשימה שלו**: כלי כתיבה שיתווסף מחר, או קוד שהשם הישן חזר אליו. לכן
כאן רשימת כלי הכתיבה **נגזרת מהרישום** (``_declares_write``, אותה הכרעה שמכניסה כלי לתור
הכתיבה), וכלי כתיבה שאינו מסווג נופל בשומר עד שמישהו יחליט אם הוא כותב גוף; ומה שלא נקרא
כאן — כלי הקריאה, וכלי כתיבה שאינם כותבים גוף — נשמר בסריקה של הקוד ושל התיאורים.

**כל ערך נבדק בערך המדויק שלו** (``is True``), ולא בקיום המפתח: הקוטביות התהפכה בשינוי השם, וטסט
שבודק רק שהמפתח קיים עובר גם כשהערכים הפוכים. **המוטציות שחייבות להפיל את הטסטים כאן:** היפוך שני
הערכים ב-``backend._content_verdict``; ``_save_verification`` ב-``handlers.py`` שמחזיר ``{}``
(השדה נעלם מכלי העריכה ומכלי הפתקים שבונים את התשובה ביד); ובשומר — כלי כתיבה חדש ברישום
שאינו באף אחת משתי הרשימות.

**דרך הממשק**, ב-session של הפרוטוקול מעל ``ProductionBackend`` אמיתי ו-``build_mcp`` של הייצור, כמו
ב-``tests/test_mcp_note_answer_shape.py``: ה-handlers בונים חלק מהתשובות מחדש אחרי ה-backend, ולכן
מה שנבדק הוא מה שעובר בחוט.
"""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path
from collections.abc import Callable

import pytest

pytest.importorskip("mcp")

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``. מיובאים מחלקה ופונקציה, לא
# fixture (``TESTING-PATTERNS.md`` T3): ``build_store`` נכתב כפונקציה בדיוק כדי שייבנו עליו.
from _save_layer_harness import clear_local_cache  # noqa: E402
from test_mcp_note_answer_shape import _Server, build_store  # noqa: E402

#: השם הישן. כתוב כאן כמחרוזת, כי זה בדיוק מה שאסור שיחזור — לא מיובא משום מקום.
OLD_NAME = "content_changed"
#: השם שהלקוחות קוראים, כתוב ביד ולא מיובא מ-``handlers.STORED_AS_SENT``: טסט שגוזר את הציפייה
#: ואת הבדיקה מאותו קבוע היה עובר גם כשהקבוע עצמו שונה בטעות.
NEW_NAME = "stored_as_sent"

REPO_ROOT = Path(__file__).resolve().parents[1]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


#: כלי שכותב גוף ← הארגומנטים של קריאה מוצלחת, מתוך ``ctx`` (מה שההכנה יצרה). **הסדר הוא סדר
#: הקריאות**: כל כלי עובד על מה שהקודמים לו השאירו — הקובץ ``a.md`` והפתק ``ctx["note"]``.
_BODY_WRITER_CALLS: dict[str, Callable[[dict], dict]] = {
    "codekeeper_save_file": lambda ctx: {"file_name": "new.md", "code": "# חדש\n"},
    "codekeeper_edit_file": lambda ctx: {"file_name": "a.md", "old_string": "b", "new_string": "c"},
    "codekeeper_multi_edit_file": lambda ctx: {
        "file_name": "a.md", "edits": [{"old_string": "c", "new_string": "d"}]},
    "codekeeper_append_file": lambda ctx: {"file_name": "a.md", "content": "סוף\n"},
    "codekeeper_create_note": lambda ctx: {"file_name": "a.md", "content": "על קובץ", "line": 1},
    "codekeeper_create_board_note": lambda ctx: {"board_id": ctx["board"], "content": "על לוח"},
    "codekeeper_create_repo_note": lambda ctx: {
        "repo_name": "repo", "repo_path": "a.py", "content": "על ריפו"},
    "codekeeper_update_note": lambda ctx: {"note_id": ctx["note"], "content": "אחרי עדכון"},
    "codekeeper_note_str_replace": lambda ctx: {
        "note_id": ctx["note"], "old_string": "עדכון", "new_string": "החלפה"},
    "codekeeper_note_view_save": lambda ctx: {
        "note_id": ctx["note"], "content": "מהתצוגה",
        "expected_content_sha256": _sha("אחרי החלפה")},
}

#: כלי כתיבה שאינו כותב גוף ← למה. אין בו גוף שהכלי התכוון לשמור, ולכן התשובה שלו **בלי** השדה —
#: לא ``true`` ולא ``null``. **מי שמוסיף כאן שם כותב לידו למה**, כמו ב-``_WITHOUT_THE_ESCAPES_GATE``
#: של ``tests/test_mcp_server_build.py``. שהתשובות שלהם אינן נושאות את השם הישן — הסריקה של הקוד
#: שבסוף הקובץ; ו-``codekeeper_update_note`` בלי ``content``, כלי שכותב גוף רק לפעמים, נבדק בלי השדה
#: ב-``tests/test_mcp_note_answer_shape.py``.
_WRITES_NO_BODY: dict[str, str] = {
    "codekeeper_update_file_description": "מעדכן תיאור בלי גרסה חדשה; התוכן לא זז.",
    "codekeeper_add_to_collection": "משייך קובץ קיים לאוסף; לא כותב את הקובץ.",
    "codekeeper_comment_note": "תגובה בשרשור; ה-hash שלה הוא comment.body_sha256, ולא גוף של פתק.",
    "codekeeper_set_note_reminder": "כותב מועד של תזכורת, לא את הפתק.",
    "codekeeper_cancel_note_reminder": "מוחק את התזכורת של פתק.",
}


def _registered_tools() -> list:
    """כל הכלים ברישום — ``_tool_manager.list_tools()``, גם של אדמין (ראו
    ``test_no_tool_description_exceeds_the_truncation_budget`` ב-
    ``tests/test_mcp_server_build.py``)."""
    from mcp_server.server import build_mcp
    from test_mcp_server_build import _FakeBackend, _FakeRepoBackend

    return build_mcp(_FakeBackend(), repo_backend=_FakeRepoBackend())._tool_manager.list_tools()


def test_every_write_tool_is_classified_as_writing_a_body_or_not():
    """שומר מבני: כל כלי כתיבה ברישום נמצא בדיוק באחת משתי הרשימות.

    כלי כתיבה חדש נופל כאן עד שמישהו מחליט אם הוא כותב גוף — ואם כן, הטסט שמתחת קורא לו ובודק את
    התשובה שלו. ושם שכבר אינו כלי כתיבה אינו נשאר ברשימה.
    """
    from mcp_server.server import _declares_write

    writers = {tool.name for tool in _registered_tools() if _declares_write(tool.annotations)}
    assert writers, "אף כלי אינו כלי כתיבה — הרשימה נגזרת מהרישום, משהו השתנה שם"
    body, no_body = set(_BODY_WRITER_CALLS), set(_WRITES_NO_BODY)

    assert not body & no_body, f"כלי בשתי הרשימות: {sorted(body & no_body)}"
    unclassified = sorted(writers - body - no_body)
    assert not unclassified, (
        "כלי כתיבה שאינו מסווג — הוסיפו אותו ל-_BODY_WRITER_CALLS או ל-_WRITES_NO_BODY: "
        f"{unclassified}")
    stale = sorted((body | no_body) - writers)
    assert not stale, f"ברשימה, ואינו כלי כתיבה ברישום: {stale}"


@pytest.fixture
def server(monkeypatch):
    store = build_store(monkeypatch)
    yield _Server(monkeypatch, store)
    clear_local_cache()


async def test_every_body_writer_answers_stored_as_sent_true_and_never_the_old_name(server):
    """כל כלי שכותב גוף, בכתיבה ששמרה בדיוק את מה שהכלי התכוון לשמור: ``stored_as_sent`` הוא
    ``true``, בלי ``content_diff``, ובלי ``content_changed``. ומה שבאוסף הוא מה שנשלח — העוגן
    שהכתיבה קרתה."""
    board = await server.board()
    await server.ok("codekeeper_save_file", file_name="a.md", code="# a\nb\n")
    created = await server.ok("codekeeper_create_board_note", board_id=board, content="לפני")
    note = created["note"]["id"]
    ctx = {"board": board, "note": note}

    called = []
    for tool, arguments in _BODY_WRITER_CALLS.items():
        res = await server.ok(tool, **arguments(ctx))
        assert res[NEW_NAME] is True, (tool, res)
        assert OLD_NAME not in res and "content_diff" not in res, (tool, res)
        called.append(tool)

    assert called == list(_BODY_WRITER_CALLS)
    assert server.stored(note)["content"] == "מהתצוגה"
    assert server.store.raw["code_snippets"].find_one(
        {"file_name": "a.md", "version": 4})["code"] == "# a\nd\nסוף\n"


def test_no_tool_or_parameter_description_names_the_old_field():
    """אף תיאור ב-``tools/list`` — של כלי, של פרמטר, או של שדה בתוך פריט של רשימה — אינו נוקב בשם
    הישן.

    תיאור שנשאר עם ``content_changed`` היה מלמד סוכן לחפש שדה שהתשובה כבר אינה נושאת, ומשפט שאומר
    ``content_changed: false`` כסימן לתקינות היה נקרא מעכשיו הפוך. כל הכלים, גם של קריאה.

    **והבקרה בטסט עצמו:** השם החדש כן מופיע בתיאור של כל כלי כתיבה של קבצים, כדי שתיאורים שלא נקראו
    בכלל (רשימה ריקה, שדה אחר) לא יעברו בשקט.
    """
    found, naming_the_field = [], set()
    for tool in _registered_tools():
        # מפתח שאינו יכול להיות שם של פרמטר: ל-``codekeeper_save_file`` יש פרמטר בשם
        # ``description``, ותיאור הפרמטר היה דורס את תיאור הכלי.
        texts = {"(tool)": tool.description or ""}
        for name, spec in (tool.parameters.get("properties") or {}).items():
            texts[name] = spec.get("description") or ""
            for field, inner in ((spec.get("items") or {}).get("properties") or {}).items():
                texts[f"{name}[].{field}"] = inner.get("description") or ""
        found += [f"{tool.name}.{where}" for where, text in texts.items() if OLD_NAME in text]
        if NEW_NAME in texts["(tool)"]:
            naming_the_field.add(tool.name)

    assert {"codekeeper_save_file", "codekeeper_edit_file", "codekeeper_multi_edit_file",
            "codekeeper_append_file"} <= naming_the_field, naming_the_field
    assert not found, f"תיאור שנוקב בשם הישן: {found}"


def _string_constants_outside_docstrings(tree: ast.AST) -> list[ast.Constant]:
    """כל מחרוזת בקוד שאינה docstring — מפתח של dict, ערך, ארגומנט. docstring הוא פרוזה, וטקסט
    שמזכיר את השם הישן כהיסטוריה אינו תשובה של כלי. הערות אינן בעץ בכלל."""
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docstrings.add(id(body[0].value))
    return [node for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in docstrings]


def test_no_code_under_mcp_server_writes_the_old_name():
    """שומר מבני לכלים שהטסט שמעל אינו קורא להם — כלי הקריאה, כלי כתיבה שאינם כותבים גוף, וכל מה
    שיתווסף: אף מחרוזת בקוד של ``mcp_server/`` אינה מכילה את השם הישן, כך שאף תשובה אינה יכולה לבנות
    אותו, וגם לא תיאור של כלי.

    **הבקרה בטסט עצמו** — אותה סריקה מוצאת את השם החדש בדיוק פעם אחת, בקבוע שב-``handlers.py``, כדי
    שסריקה שנשברה (קובץ שלא נקרא, עץ ריק) לא תעבור בשקט, וכדי שעותק שני של השם כמחרוזת ייתפס: מקור
    אחד לשם הוא מה שמונע רשימה של "העבר אם קיים" ששוכחת אותו.
    """
    found, new_name_at = [], []
    for path in sorted((REPO_ROOT / "mcp_server").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in _string_constants_outside_docstrings(tree):
            where = f"{path.relative_to(REPO_ROOT)}:{node.lineno}"
            if OLD_NAME in node.value:
                found.append(where)
            if node.value == NEW_NAME:
                new_name_at.append(where)

    assert len(new_name_at) == 1 and new_name_at[0].startswith("mcp_server/handlers.py:"), (
        f"השם החדש כמחרוזת צריך לשבת רק בקבוע STORED_AS_SENT ב-handlers.py: {new_name_at}")
    assert not found, f"השם הישן במחרוזת בקוד: {found}"
