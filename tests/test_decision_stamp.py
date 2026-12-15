"""החותמת "הוחלט בלעדיך" — השכבה הטהורה (``sticky_notes_target``), והכלל שרק היא כותבת את שני השדות.

**למה טסט מבני.** לחותמת שני שדות שמתארים מצב אחד — זמן ההדלקה ו"נראתה" — וכמה כותבים: ה-MCP (הדלקה), הראוטים
של הוובאפ ("נראתה" וכיבוי), ההעברה לארכיון והשחזור מגיבוי. כותב שבונה ``$set`` או ``$unset`` של אחד מהם בעצמו
יכול להשאיר "נראתה" בלי חותמת, או "נראתה" של הדלקה קודמת על הדלקה חדשה — הלקח של התזכורת (``status`` מול
``ack_at``). לכן כל כתיבה עוברת בפונקציות של ``sticky_notes_target``, והסורק שבסוף נופל על כל עדכון אחר שנוגע בהם.
"""

from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

import pytest

import sticky_notes_target as snt
from file_dates import parse_stored_instant, stored_instant
from note_reminder_state import occurrence_key, parse_remind_at

ROOT = Path(__file__).resolve().parents[1]
OWNER = ROOT / "sticky_notes_target.py"

AT = snt.DECISION_STAMP_FIELD
SEEN = snt.DECISION_STAMP_SEEN_FIELD
NOW = datetime(2026, 12, 15, 10, 0, 0, 123456, tzinfo=timezone.utc)


def _apply(doc: dict, update: dict) -> dict:
    """``$set`` ו-``$unset`` על מסמך בזיכרון — מספיק לשדות שטוחים."""
    out = dict(doc)
    out.update(update.get("$set", {}))
    for field in update.get("$unset", {}):
        out.pop(field, None)
    return out


# -- הרזולוציה ----------------------------------------------------------------------

def test_the_stored_instant_is_utc_milliseconds():
    assert stored_instant(NOW) == datetime(2026, 12, 15, 10, 0, 0, 123000, tzinfo=timezone.utc)
    naive = datetime(2026, 12, 15, 10, 0, 0, 999999)
    assert stored_instant(naive) == datetime(2026, 12, 15, 10, 0, 0, 999000, tzinfo=timezone.utc)
    other_zone = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone(timedelta(hours=2)))
    assert stored_instant(other_zone) == datetime(2026, 12, 15, 10, 0, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("raw", [None, ""])
def test_no_instant_is_none(raw):
    assert parse_stored_instant(raw, field="lit_at") is None


@pytest.mark.parametrize("raw", [123, ["x"], {"a": 1}, "0001-01-01T00:00:00+03:00"])
def test_a_bad_instant_is_a_value_error_that_names_the_field(raw):
    with pytest.raises(ValueError, match="lit_at"):
        parse_stored_instant(raw, field="lit_at")


def test_a_string_that_is_not_iso_is_a_value_error():
    """הודעה של ``datetime.fromisoformat`` עצמו — כמו שהיה ב-``parse_remind_at`` לפני שהכלל עבר ל-``file_dates``."""
    with pytest.raises(ValueError):
        parse_stored_instant("not a date", field="lit_at")


def test_the_reminder_key_is_the_same_rule():
    """``occurrence_key`` ו-``parse_remind_at`` מאצילים לכלל האחד, באותן הודעות שגיאה כמו קודם."""
    assert occurrence_key(NOW) == stored_instant(NOW)
    assert parse_remind_at("2026-12-15T10:00:00.123456Z") == stored_instant(NOW)
    with pytest.raises(ValueError, match="remind_at must be an ISO string"):
        parse_remind_at(5)
    with pytest.raises(ValueError, match="remind_at is outside the supported datetime range"):
        parse_remind_at("0001-01-01T00:00:00+03:00")


# -- המעברים ------------------------------------------------------------------------

def test_lighting_writes_a_new_lighting_and_drops_seen():
    write = snt.decision_stamp_lit(NOW)
    assert write.as_update() == {"$set": {AT: stored_instant(NOW)}, "$unset": {SEEN: ""}}


def test_lighting_again_brings_the_stamp_back_over_the_text():
    """הדלקה של פתק שהחותמת שלו כבר נראתה — היא הדלקה חדשה: זמן אחר, ובלי "נראתה"."""
    seen = {AT: stored_instant(NOW), SEEN: stored_instant(NOW + timedelta(minutes=1))}
    later = NOW + timedelta(minutes=5)
    after = _apply(seen, snt.decision_stamp_lit(later).as_update())
    assert snt.decision_stamp_state(after) == snt.DecisionStamp(lit_at=stored_instant(later), seen=False)


def test_a_new_note_is_born_lit_only_when_asked():
    assert snt.decision_stamp_insert_fields(None) == {}
    assert snt.decision_stamp_insert_fields(NOW) == {AT: stored_instant(NOW)}


def test_seen_is_written_only_on_the_lighting_the_screen_showed():
    lit_at = stored_instant(NOW)
    assert snt.decision_stamp_seen_filter(lit_at) == {AT: lit_at, SEEN: None}
    assert snt.decision_stamp_seen(NOW).as_update() == {"$set": {SEEN: stored_instant(NOW)}}


def test_clearing_removes_both_fields_and_only_for_the_shown_lighting():
    lit_at = stored_instant(NOW)
    assert snt.decision_stamp_shown_filter(lit_at) == {AT: lit_at}
    assert snt.decision_stamp_cleared().as_update() == {"$unset": {AT: "", SEEN: ""}}


@pytest.mark.parametrize(
    "doc, expected",
    [
        ({}, snt.DecisionStamp(None, False)),
        ({AT: stored_instant(NOW)}, snt.DecisionStamp(stored_instant(NOW), False)),
        ({AT: stored_instant(NOW), SEEN: stored_instant(NOW)}, snt.DecisionStamp(stored_instant(NOW), True)),
        # ערך פגום — חותמת שאין בה זמן הייתה חותמת שאי אפשר לכבות
        ({AT: "2026-12-15T10:00:00Z"}, snt.DecisionStamp(None, False)),
        ({AT: True}, snt.DecisionStamp(None, False)),
        # "נראתה" בלי חותמת אינו "נראתה"
        ({SEEN: stored_instant(NOW)}, snt.DecisionStamp(None, False)),
        ({AT: stored_instant(NOW), SEEN: "yes"}, snt.DecisionStamp(stored_instant(NOW), False)),
    ],
)
def test_the_state_is_read_only_from_dates(doc, expected):
    assert snt.decision_stamp_state(doc) == expected


def test_the_stamp_is_not_an_edit():
    """הדלקה, "נראתה" וכיבוי אינם שדות עריכה — ``updated_at`` לא זז בהם (``drop_unchanged_edits``)."""
    assert not set(snt.DECISION_STAMP_FIELDS) & set(snt.NOTE_EDIT_FIELDS)
    edit = snt.drop_unchanged_edits({"content": "x"}, snt.decision_stamp_lit(NOW).set_fields)
    assert edit.edited == ()


# -- מה עובר עם הפתק ----------------------------------------------------------------

def test_archiving_drops_the_stamp_and_seen():
    update = snt.archive_note_update(archived_at=NOW, title="שם")
    assert {AT, SEEN} <= set(update["$unset"])
    note = {"board_id": "b" * 24, "content": "x", AT: stored_instant(NOW), SEEN: stored_instant(NOW)}
    assert snt.decision_stamp_state(_apply(note, update)) == snt.DecisionStamp(None, False)


def test_moving_to_another_board_keeps_the_stamp_and_seen():
    update = snt.board_move_update(board_id="c" * 24, title=None)
    touched = set(update.get("$set", {})) | set(update.get("$unset", {}))
    assert not touched & {AT, SEEN}
    note = {"board_id": "b" * 24, "content": "x", AT: stored_instant(NOW), SEEN: stored_instant(NOW)}
    assert snt.decision_stamp_state(_apply(note, update)) == snt.DecisionStamp(stored_instant(NOW), True)


# -- רק השכבה הטהורה כותבת את השדות -------------------------------------------------

_SKIP_DIRS = frozenset({"tests", ".git", "node_modules", "venv", ".venv", "site-packages", "__pycache__"})
_STAMP_NAMES = frozenset({"DECISION_STAMP_FIELD", "DECISION_STAMP_SEEN_FIELD"})
_OPERATORS = frozenset({"$set", "$unset", "$setOnInsert", "$rename"})
_INSERTS = frozenset({"insert_one", "insert_many", "replace_one", "find_one_and_replace"})


def _python_files() -> Iterator[Path]:
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if any(part in _SKIP_DIRS for part in rel.parts) or path == OWNER:
            continue
        yield path


def _is_stamp_key(key: ast.AST | None) -> bool:
    if isinstance(key, ast.Constant):
        return key.value in (AT, SEEN)
    if isinstance(key, ast.Name):
        return key.id in _STAMP_NAMES
    return isinstance(key, ast.Attribute) and key.attr in _STAMP_NAMES


def _offences(source: str) -> list[tuple[int, str]]:
    """עדכון שה-``$set``/``$unset`` שלו נושא שדה של החותמת, ומסמך מילולי עם שדה כזה בפונקציה שמכניסה מסמכים."""
    found: list[tuple[int, str]] = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if isinstance(key, ast.Constant) and key.value in _OPERATORS and isinstance(value, ast.Dict):
                if any(_is_stamp_key(k) for k in value.keys):
                    found.append((node.lineno, f"{key.value} writes the stamp"))
    for func in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        inserts = any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _INSERTS
            for n in ast.walk(func)
        )
        if not inserts:
            continue
        for node in ast.walk(func):
            if isinstance(node, ast.Dict) and any(_is_stamp_key(k) for k in node.keys):
                found.append((node.lineno, f"{func.name} builds a document with the stamp"))
    return sorted(set(found))


def test_only_the_pure_layer_writes_the_stamp():
    offences = [
        f"{path.relative_to(ROOT)}:{line}: {what}"
        for path in _python_files()
        for line, what in _offences(path.read_text(encoding="utf-8"))
    ]
    assert not offences, (
        "שדות החותמת נכתבים מחוץ ל-sticky_notes_target.py — עברו דרך decision_stamp_lit / decision_stamp_seen / "
        f"decision_stamp_cleared / decision_stamp_insert_fields / decision_stamp_restored_fields: {offences}"
    )


def test_the_scan_sees_every_shape_of_a_second_writer():
    """הסורק עצמו: כל צורה של כותב שני נתפסת, וקריאה, היטלה ותשובה — לא."""
    caught = _offences(
        "def a(db):\n    db.sticky_notes.update_one({}, {'$set': {'decided_without_you_seen_at': now}})\n"
        "def b(db):\n    db.sticky_notes.update_one({}, {'$unset': {DECISION_STAMP_FIELD: ''}})\n"
        "def c(db):\n    upd = {'$set': {snt.DECISION_STAMP_SEEN_FIELD: now}}\n"
        "def d(db):\n    doc = {'content': 'x', 'decided_without_you_at': now}\n    db.sticky_notes.insert_one(doc)\n"
    )
    assert [what for _, what in caught] == [
        "$set writes the stamp", "$unset writes the stamp", "$set writes the stamp",
        "d builds a document with the stamp",
    ]
    assert _offences(
        "def read(db):\n    return db.sticky_notes.find_one({}, {DECISION_STAMP_FIELD: 1})\n"
        "def answer(doc):\n    return {'decided_without_you_at': iso(doc.get(DECISION_STAMP_FIELD))}\n"
        "def lit(db):\n    db.sticky_notes.update_one(f, snt.decision_stamp_lit(now).as_update())\n"
        "def create(db):\n    db.sticky_notes.insert_one({'content': 'x', **decision_stamp_insert_fields(now)})\n"
    ) == []


# -- גיבוי ושחזור -------------------------------------------------------------------


@pytest.mark.parametrize(
    "lit, seen, expected",
    [
        (NOW, None, {AT: stored_instant(NOW)}),
        (NOW, NOW, {AT: stored_instant(NOW), SEEN: stored_instant(NOW)}),
        (None, NOW, {}),  # "נראתה" בלי חותמת אינו נכתב
        (None, None, {}),
    ],
)
def test_the_restored_fields_keep_the_invariant(lit, seen, expected):
    assert snt.decision_stamp_restored_fields(lit, seen) == expected


@pytest.mark.parametrize("kind", ["file", "board", "repo"])
def test_a_restored_note_comes_back_with_its_stamp_and_seen(kind):
    from services.personal_backup_service import _restored_note_doc

    record = {"content": "x", AT: "2026-12-15T10:00:00.123+00:00", SEEN: "2026-12-15T11:00:00+00:00"}
    doc = _restored_note_doc(record, kind=kind, target={}, user_id=7, now=NOW)
    assert doc[AT] == datetime(2026, 12, 15, 10, 0, 0, 123000, tzinfo=timezone.utc)
    assert doc[SEEN] == datetime(2026, 12, 15, 11, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "record",
    [
        {AT: "not a date", SEEN: "2026-12-15T11:00:00+00:00"},   # ערוך ביד — ערך פגום אינו חותמת
        {SEEN: "2026-12-15T11:00:00+00:00"},                    # "נראתה" בלי חותמת
        {AT: 5},
    ],
)
def test_a_restored_note_with_a_broken_stamp_comes_back_without_it(record):
    from services.personal_backup_service import _restored_note_doc

    doc = _restored_note_doc({"content": "x", **record}, kind="board", target={}, user_id=7, now=NOW)
    assert AT not in doc and SEEN not in doc


def test_an_archived_note_is_restored_without_a_stamp():
    from services.personal_backup_service import _restored_note_doc

    record = {"content": "x", "title": "שם", AT: "2026-12-15T10:00:00+00:00", SEEN: "2026-12-15T11:00:00+00:00"}
    doc = _restored_note_doc(record, kind="archive", target={}, user_id=7, now=NOW)
    assert AT not in doc and SEEN not in doc
