"""מי כותב את שדות הזהות ואת הדריכה של תזכורת: רק ``note_reminder_store.py``.

לתזכורת שני כותבים — הראוט של הוובאפ וכלי ה-MCP — ושולח הפוש אינו שואל מי כתב. המסמך זהה רק כל
עוד שדות הזהות (``user_id``, ``note_id``, ``file_id``, ``board_id``) והדריכה (``armed_fields``) נכתבים
במקום אחד. כותב שלישי שבונה אותם בעצמו הוא ``derived-field-added-to-one-writer`` — ``board_id`` כבר
נוסף פעם אחת באיחור, ובלעדיו התראה על פתק לוח לא ידעה לאן להיפתח.

**מה מותר מחוץ למודול, ובכוונה:** שינוי של מחזור החיים על מסמך קיים — הדחייה
(``snoozed_fields``), האישור (``acknowledge_fields``), התפיסה והסימון של שולח הפוש
(``push_claimed_*``, ``needs_push``), והמיגרציות. אלה אינם יוצרים מסמך ואינם נוגעים בזהות.

**מה אסור** בכל קובץ פייתון בריפו, חוץ מ-``tests/`` ומהמודול עצמו — על כל ביטוי שמגיע לאוסף
(``db.note_reminders``, ``db["note_reminders"]``, ``db[NOTE_REMINDERS_COLLECTION]``,
``self._reminders_coll()``, או שם שהוצב מאחד מהם באותה פונקציה):

- יצירה או החלפה של מסמך: ``insert_one``, ``insert_many``, ``replace_one``, ``find_one_and_replace``,
  ``bulk_write``, וכל עדכון עם ``upsert`` שאינו ``False`` מילולית;
- עדכון ש-``$set`` או ``$setOnInsert`` שלו נושא שדה זהות, פריסה (``**x``) שאי אפשר לדעת מה בה, או
  pipeline;
- וקריאה ל-``armed_fields`` מכל מקום מלבד המודול (ו-``note_reminder_state``, שמגדיר אותה).

העברת האוסף לפונקציה של המודול (``arm_note_reminder(coll, ...)``) אינה כתיבה כאן, ובשביל זה היא
קיימת. אותו מבנה של ``tests/test_note_threads_single_writer.py``.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Iterator

ROOT = Path(__file__).resolve().parents[1]
OWNER = ROOT / "note_reminder_store.py"
STATE = ROOT / "note_reminder_state.py"

_CREATES = frozenset({"insert_one", "insert_many", "replace_one", "find_one_and_replace", "bulk_write"})
_UPDATES = frozenset({"update_one", "update_many", "find_one_and_update"})
_IDENTITY = frozenset({"user_id", "note_id", "file_id", "board_id"})
_SKIP_DIRS = frozenset({"tests", ".git", "node_modules", "venv", ".venv", "site-packages", "__pycache__"})
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _python_files() -> Iterator[Path]:
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if any(part in _SKIP_DIRS for part in rel.parts) or path in (OWNER, STATE):
            continue
        yield path


def _reaches_reminders(node: ast.AST) -> bool:
    """האם הביטוי הוא האוסף: מנוי במחרוזת או בקבוע, מאפיין, או המשיג של ה-backend."""
    if isinstance(node, ast.Subscript):
        key = node.slice
        if isinstance(key, ast.Constant) and key.value == "note_reminders":
            return True
        if isinstance(key, ast.Name) and key.id == "NOTE_REMINDERS_COLLECTION":
            return True
        if isinstance(key, ast.Attribute) and key.attr == "NOTE_REMINDERS_COLLECTION":
            return True
    if isinstance(node, ast.Attribute) and node.attr == "note_reminders":
        return True
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "_reminders_coll"


def _own_nodes(scope: ast.AST) -> Iterator[ast.AST]:
    """הצמתים של ``scope`` **בלי** פונקציות מקוננות — לכל פונקציה הכינויים שלה."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, _FUNCTIONS):
            stack.extend(ast.iter_child_nodes(node))


def _argument(call: ast.Call, position: int, keyword: str) -> ast.AST | None:
    if len(call.args) > position:
        return call.args[position]
    return next((kw.value for kw in call.keywords if kw.arg == keyword), None)


def _update_offence(update: ast.AST | None) -> str | None:
    """למה העדכון כותב זהות — או ``None``. עדכון שאינו מילון מילולי (קריאה לפונקציה) עובר."""
    if isinstance(update, (ast.List, ast.ListComp)):
        return "pipeline"
    if not isinstance(update, ast.Dict):
        return None
    for key, value in zip(update.keys, update.values):
        if not (isinstance(key, ast.Constant) and key.value in ("$set", "$setOnInsert")):
            continue
        if not isinstance(value, ast.Dict):
            continue  # ``{"$set": snoozed_fields(...)}`` — שדות מחזור חיים מהמודול
        for field in value.keys:
            if field is None:
                return f"{key.value} with a ** spread"
            if isinstance(field, ast.Constant) and field.value in _IDENTITY:
                return f"{key.value} writes {field.value}"
    return None


def _offences(source: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        if name == "armed_fields":
            found.append((node.lineno, "armed_fields"))
    scopes = [tree, *(n for n in ast.walk(tree) if isinstance(n, _FUNCTIONS))]
    for scope in scopes:
        nodes = list(_own_nodes(scope))
        aliases = {
            target.id
            for node in nodes if isinstance(node, ast.Assign) and _reaches_reminders(node.value)
            for target in node.targets if isinstance(target, ast.Name)
        }
        for node in nodes:
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            receiver = node.func.value
            if not (_reaches_reminders(receiver) or (isinstance(receiver, ast.Name) and receiver.id in aliases)):
                continue
            method = node.func.attr
            if method in _CREATES:
                found.append((node.lineno, method))
                continue
            if method not in _UPDATES:
                continue
            upsert = next((kw.value for kw in node.keywords if kw.arg == "upsert"), None)
            if upsert is not None and not (isinstance(upsert, ast.Constant) and upsert.value is False):
                found.append((node.lineno, f"{method} upsert"))
                continue
            why = _update_offence(_argument(node, 1, "update"))
            if why:
                found.append((node.lineno, f"{method} {why}"))
    return sorted(set(found))


def test_only_the_store_writes_the_identity_and_arming_of_a_reminder():
    offences = [
        f"{path.relative_to(ROOT)}:{line}: {what}"
        for path in _python_files()
        for line, what in _offences(path.read_text(encoding="utf-8"))
    ]
    assert not offences, (
        "תזכורת נוצרת, או שדות הזהות והדריכה שלה נכתבים, מחוץ ל-note_reminder_store.py — עברו דרך "
        f"arm_note_reminder / cancel_note_reminder / delete_note_reminders: {offences}"
    )


def test_every_service_declares_the_index_the_writers_lean_on_at_startup():
    """``user_note_idx`` מוצהר ב-``_create_indexes`` — המסלול ששני הכותבים עוברים בעלייה — ולא רק
    ב-``_ensure_indexes`` של הוובאפ, שם הוא ישב עד שה-MCP התחיל לכתוב לאוסף
    (``BY-STACK/mongodb.md``, "אינדקס שמוצהר במקום שהכותב אינו עובר בו"). נבדק ב-AST ולא בהרצה:
    ``_create_indexes`` בונה עשרות אינדקסים על אוספים אחרים. שהמפרט נבנה באמת במסד —
    ``tests/test_note_reminder_store_mongo.py``."""
    tree = ast.parse((ROOT / "database" / "manager.py").read_text(encoding="utf-8"))
    create = next(node for node in ast.walk(tree)
                  if isinstance(node, ast.FunctionDef) and node.name == "_create_indexes")
    called = {node.func.attr for node in ast.walk(create)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
    assert "_create_note_reminders_indexes" in called


def test_the_scan_sees_every_shape_of_a_second_writer():
    """הסורק עצמו: כל צורה של כותב שני נתפסת, והשינויים המותרים במחזור החיים — לא."""
    caught = _offences(
        "def a(db):\n    db.note_reminders.update_one({}, {'$set': {}}, upsert=True)\n"
        "def b(db):\n    db['note_reminders'].insert_one({})\n"
        "def c(db):\n    coll = db[NOTE_REMINDERS_COLLECTION]\n    coll.update_one({}, {'$set': {'board_id': ''}})\n"
        "def d(self):\n    self._reminders_coll().find_one_and_update({}, {'$set': {**scope}})\n"
        "def e(db):\n    db.note_reminders.update_many({}, [{'$set': {'x': 1}}])\n"
        "def f(now):\n    return {'$set': armed_fields(now, now)}\n"
        "def g(db):\n    db[store.NOTE_REMINDERS_COLLECTION].replace_one({}, {})\n"
    )
    assert [what for _, what in caught] == [
        "update_one upsert", "insert_one", "update_one $set writes board_id",
        "find_one_and_update $set with a ** spread", "update_many pipeline", "armed_fields", "replace_one",
    ]
    assert _offences(
        "def snooze(db):\n    db.note_reminders.update_one(f, {'$set': snoozed_fields(t, n)})\n"
        "def ack(db):\n    db.note_reminders.update_one(f, {'$set': acknowledge_fields(n)})\n"
        "def claim(db):\n    db.note_reminders.update_one(f, {'$set': {'push_claimed_by': o}})\n"
        "def sent(db):\n    db.note_reminders.update_one(f, {'$set': {'needs_push': False}}, upsert=False)\n"
        "def arm(db):\n    return note_reminder_store.arm_note_reminder(db.note_reminders, db.sticky_notes)\n"
        "def read(db):\n    return db.note_reminders.find_one({})\n"
    ) == []
