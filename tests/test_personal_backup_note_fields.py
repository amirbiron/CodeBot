"""כל שדה שמסלול יצירה של פתק כותב — חוזר גם בשחזור מגיבוי.

**למה הטסט הזה קיים.** עד דצמבר 2026 כל אחד משלושת מסלולי השחזור (קובץ, לוח, ארכיון) ב-
``services/personal_backup_service.py`` בנה את מסמך הפתק ביד ובחר בעצמו אילו שדות להעתיק. כשנוסף לפתקים
שם (``title``) הוא נכנס ליצירה בוובאפ וב-MCP, ובשחזור — רק לארכיון: פתק על קובץ ופתק לוח חזרו מגיבוי בלי השם,
בלי שום שגיאה. זה ``derived-field-added-to-one-writer`` (amir-bug-patterns), והתיקון שלו הוא בונה אחד
(``_restored_note_doc``) **וטסט מבני**, כי בונה משותף אינו מונע מהשדה הבא להישכח בו.

**מה נבדק:** לכל סוג יעד, המפתחות של המסמך ש-``_restored_note_doc`` בונה שווים לאיחוד המפתחות שמסלולי
היצירה של אותו סוג כותבים — נקראים מה-AST של הקוד, ולא מרשימה שכתובה כאן. שדה חדש ב-``create_note`` של
הוובאפ, למשל, מפיל את הטסט עד שהשחזור יישא אותו. שדות היעד (``TARGET_FIELDS``) מחוץ להשוואה: הם נבנים
ב-``build_note_target`` ונבדקים בטסטים של השחזור עצמו (``tests/test_personal_backup_restore_notes.py``).

**ומי הם הכותבים — נסרק, לא מוכרז.** הטסט האחרון סורק את כל הריפו אחרי ``insert_one`` לאוסף ``sticky_notes``,
ונופל על כותב שאינו ברשימה שלמטה: טסט שבודק רק את הכותבים הידועים מאשר את הרשימה ולא את שלמותה.
"""

from __future__ import annotations

import ast
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import pytest

import sticky_notes_target as snt
from services.personal_backup_service import _restored_note_doc

ROOT = Path(__file__).resolve().parents[1]

#: מסלולי היצירה של פתק, לכל סוג יעד: ``(קובץ, שם הפונקציה)``. ``_new_note_doc`` של ה-MCP בונה את פתקי הלוח
#: והריפו של ``create_board_note`` ו-``create_repo_note`` שם.
CREATORS: dict[str, tuple[tuple[str, str], ...]] = {
    "file": (("webapp/sticky_notes_api.py", "create_note"), ("mcp_server/backend.py", "create_note")),
    "board": (("webapp/sticky_notes_api.py", "create_board_note"), ("mcp_server/backend.py", "_new_note_doc")),
    "repo": (("webapp/sticky_notes_api.py", "create_repo_note"), ("mcp_server/backend.py", "_new_note_doc")),
}

#: כל הפונקציות שכותבות מסמך חדש ל-``sticky_notes`` — ``(קובץ, פונקציה)``. ``create_board_note`` ו-
#: ``create_repo_note`` של ה-MCP כותבים את מה ש-``_new_note_doc`` בנה.
KNOWN_INSERTERS = {
    ("webapp/sticky_notes_api.py", "create_note"),
    ("webapp/sticky_notes_api.py", "create_board_note"),
    ("webapp/sticky_notes_api.py", "create_repo_note"),
    ("mcp_server/backend.py", "create_note"),
    ("mcp_server/backend.py", "create_board_note"),
    ("mcp_server/backend.py", "create_repo_note"),
    ("services/personal_backup_service.py", "_insert_restored_note"),
}

TARGET_KEYS = set().union(*snt.TARGET_FIELDS.values())

#: שדות שרק השחזור כותב, ולכן אינם אצל מסלולי היצירה — ``restored_from``, הזהות של הפתק שממנו שוחזר
#: (``_backup_identity``). הם מחוץ להשוואה, ונבדקים בנפרד (``test_the_restored_note_carries_its_source_identity``).
RESTORE_ONLY_KEYS = {"restored_from"}

#: הפונקציות שמחזירות שדות ונפרסות לתוך מסמך הפתק (``**note_position_fields(...)``). המפתחות שלהן נקראים
#: מהפונקציה עצמה, כדי ששינוי בהן יגיע גם לכאן.
SPREAD_HELPERS = {
    "note_position_fields": lambda: set(snt.note_position_fields(None, None)),
    "note_size_fields": lambda: set(snt.note_size_fields(None, None)),
    # פתק שסוכן יוצר עם החותמת "הוחלט בלעדיך" דולקת (``**decision_stamp_insert_fields(...)`` ב-MCP).
    "decision_stamp_insert_fields": lambda: set(snt.decision_stamp_insert_fields(datetime.now(timezone.utc))),
}


def _function(path: str, name: str) -> ast.FunctionDef:
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    found = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    assert len(found) == 1, f"{path}:{name} — נמצאו {len(found)} הגדרות"
    return found[0]


def _dict_keys(node: ast.Dict) -> set[str]:
    keys: set[str] = set()
    for key, value in zip(node.keys, node.values):
        if key is None:  # ``**something``
            if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in SPREAD_HELPERS:
                keys |= SPREAD_HELPERS[value.func.id]()
            elif isinstance(value, ast.IfExp):
                for branch in (value.body, value.orelse):
                    assert isinstance(branch, ast.Dict), ast.dump(value)
                    keys |= _dict_keys(branch)
            elif isinstance(value, ast.Name):
                pass  # ``**target`` — שדות היעד, מ-``build_note_target``
            else:
                raise AssertionError(f"צורת פריסה שהטסט אינו מכיר: {ast.dump(value)} — הוסיפו אותה כאן")
        else:
            assert isinstance(key, ast.Constant) and isinstance(key.value, str), ast.dump(key)
            keys.add(key.value)
    return keys


def _note_doc_keys(path: str, name: str) -> set[str]:
    """המפתחות של מסמך הפתק שהפונקציה בונה — המילון היחיד בה שיש בו ``content``."""
    func = _function(path, name)
    docs = [
        n for n in ast.walk(func)
        if isinstance(n, ast.Dict) and any(isinstance(k, ast.Constant) and k.value == "content" for k in n.keys)
    ]
    assert len(docs) == 1, f"{path}:{name} — נמצאו {len(docs)} מילונים עם content"
    return _dict_keys(docs[0]) - TARGET_KEYS


def _creator_keys(kind: str) -> set[str]:
    out: set[str] = set()
    for path, name in CREATORS[kind]:
        out |= _note_doc_keys(path, name)
    return out


#: רשומת גיבוי שבה כל שדה אפשרי מלא — כדי ששדה מותנה (``title``) יופיע בפלט.
FULL_BACKUP_NOTE = {
    "backup_id": "a" * 24,
    "content": "גוף",
    "title": "שם",
    "color": "yellow",
    "position_x": 10,
    "position_y": 20,
    "width": 300,
    "height": 200,
    "is_minimized": True,
    "mode": "screen",
    "line_start": 3,
    "line_end": 4,
    "anchor_id": "h-1",
    "anchor_text": "כותרת",
    "decided_without_you_at": "2026-12-01T11:00:00+00:00",
    "created_at": "2026-12-01T10:00:00+00:00",
    "updated_at": "2026-12-02T10:00:00+00:00",
}


def _restored_keys(kind: str) -> set[str]:
    doc = _restored_note_doc(
        dict(FULL_BACKUP_NOTE), kind=kind, target={}, user_id=7, now=datetime(2026, 12, 13, tzinfo=timezone.utc)
    )
    return set(doc) - TARGET_KEYS - RESTORE_ONLY_KEYS


@pytest.mark.parametrize("kind", ["file", "board", "repo", "archive"])
def test_the_restored_note_carries_its_source_identity(kind):
    doc = _restored_note_doc(
        dict(FULL_BACKUP_NOTE), kind=kind, target={}, user_id=7, now=datetime(2026, 12, 13, tzinfo=timezone.utc)
    )
    assert doc["restored_from"] == "a" * 24


@pytest.mark.parametrize("kind", sorted(CREATORS))
def test_the_restored_note_carries_every_field_its_creators_write(kind):
    creators = _creator_keys(kind)
    restored = _restored_keys(kind)
    assert restored - creators == set(), f"{kind}: השחזור כותב שדה שאף מסלול יצירה אינו כותב"
    assert creators - restored == set(), f"{kind}: שדה שמסלול יצירה כותב — ושחזור מגיבוי מאבד"


def test_the_restored_archive_note_carries_what_archiving_keeps():
    """פתק ארכיון אינו נוצר: פתק קיים עובר לארכיון (``archive_note_update``), והוא מאבד את שדות היעד, את
    ``ARCHIVE_DROPPED_PLACEMENT_FIELDS`` ואת החותמת "הוחלט בלעדיך" (``DECISION_STAMP_FIELDS``). המיקום נשאר אצלו במסד,
    אבל בארכיון אין משטח — ולכן השחזור אינו כותב אותו."""
    every_creator = set().union(*(_creator_keys(kind) for kind in CREATORS))
    kept = (every_creator - set(snt.ARCHIVE_DROPPED_PLACEMENT_FIELDS) - set(snt.DECISION_STAMP_FIELDS)
            - {"position_x", "position_y"})
    assert _restored_keys("archive") == kept


def test_the_creators_list_is_not_empty_of_meaning():
    """הבקרה של הטסט עצמו: כל מסלול יצירה כותב שם, צבע וגודל — אחרת הקריאה מה-AST כבר לא מוצאת את המסמך."""
    for kind in CREATORS:
        assert {"content", "title", "color", "width", "height"} <= _creator_keys(kind), kind


# -- מי כותב ל-sticky_notes ------------------------------------------------------

_SKIP_DIRS = frozenset({"tests", ".git", "node_modules", "venv", ".venv", "site-packages", "__pycache__"})
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _python_files() -> Iterator[Path]:
    for path in ROOT.rglob("*.py"):
        if any(part in _SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        yield path


def _reaches_notes(node: ast.AST) -> bool:
    """``db.sticky_notes``, ``db["sticky_notes"]`` או ``self._notes_coll()``."""
    if isinstance(node, ast.Attribute) and node.attr == "sticky_notes":
        return True
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and node.slice.value == "sticky_notes":
        return True
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "_notes_coll"


def _note_inserters(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for func in (n for n in ast.walk(tree) if isinstance(n, _FUNCTIONS)):
        aliases = {
            target.id
            for node in ast.walk(func) if isinstance(node, ast.Assign) and _reaches_notes(node.value)
            for target in node.targets if isinstance(target, ast.Name)
        }
        for node in ast.walk(func):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr not in ("insert_one", "insert_many"):
                continue
            receiver = node.func.value
            if _reaches_notes(receiver) or (isinstance(receiver, ast.Name) and receiver.id in aliases):
                found.add(func.name)
    return found


def test_every_note_inserter_in_the_repo_is_known_here():
    found = set()
    for path in _python_files():
        rel = path.relative_to(ROOT).as_posix()
        found |= {(rel, name) for name in _note_inserters(path)}
    assert found == KNOWN_INSERTERS, (
        "כותב חדש של מסמכי פתק — הוסיפו אותו ל-KNOWN_INSERTERS, ואם הוא יוצר פתק — גם ל-CREATORS, "
        f"כדי שהשחזור יישא את השדות שלו. נוספו: {sorted(found - KNOWN_INSERTERS)}, חסרים: {sorted(KNOWN_INSERTERS - found)}"
    )
