"""העברת פתק ללוח — השכבה הטהורה, הפונקציה המשותפת ב-``note_boards``, והראוט בוובאפ. רץ ב-CI.

שלושה מסלולים כותבים ``board_id`` של פתק קיים, וכולם עוברים ב-``note_boards.move_note_to_board`` /
``move_notes_to_board``: ההעברה מהממשק (מלוח או מהארכיון), מחיקת לוח והחזרת פתקים יתומים. הכלל המשותף:
שם שתפוס בלוח היעד מקבל סיומת "(2)", "(3)"... (הכרעת המשתמש, דצמבר 2026).

הדמה (``tests/_notes_mongo_fake.py``) אוכפת כאן את "שם אחד לכל לוח" (``unique_board_titles``) — כך שבדיקה ירוקה
אומרת שהשם באמת לא התנגש, ולא רק שהקוד חשב שהוא פנוי. האינדקס האמיתי, המרוץ האמיתי ומחיקת הלוח מקצה לקצה —
מול מונגו אמיתי, ב-``tests/test_note_board_move_mongo.py``.
"""

from __future__ import annotations

import datetime as dt

import pytest

flask = pytest.importorskip("flask")

import note_boards  # noqa: E402
import sticky_notes_target as snt  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _notes_mongo_fake import OTHER_USER, USER, _Coll, make_client  # noqa: E402

NOW = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.timezone.utc)
NOTE = "a" * 24
NOTE2 = "b" * 24
BOARD_A = "1" * 24
BOARD_B = "2" * 24
FOREIGN_BOARD = "3" * 24


# ---------------------------------------------------------------------------
# השכבה הטהורה
# ---------------------------------------------------------------------------


def test_a_suffix_is_a_space_and_a_number_in_parentheses():
    assert snt.title_with_suffix("רעיונות", 2) == "רעיונות (2)"
    assert snt.title_with_suffix("רעיונות", 17) == "רעיונות (17)"


def test_a_title_that_already_ends_with_a_suffix_gets_another_one():
    """הפונקציה אינה מפרשת את השם (הנחה 4, שאושרה): "(2)" שכבר בשם נשאר, ומתווספת סיומת."""
    assert snt.title_with_suffix("שם (2)", 2) == "שם (2) (2)"


def test_a_long_title_is_cut_so_the_suffix_fits_the_cap_and_the_result_is_canonical():
    base = "א" * (snt.MAX_NOTE_TITLE - 6) + " ב" * 3
    for n in (2, 10, 1234):
        out = snt.title_with_suffix(base, n)
        assert len(out) <= snt.MAX_NOTE_TITLE
        assert out.endswith(f" ({n})")
        # קנוני: בלי רווח כפול בנקודת הקיצוץ, ובדיוק מה ש-``normalize_note_title`` היה שומר
        assert snt.normalize_note_title(out) == out


def test_a_suffix_that_leaves_no_room_for_the_title_is_refused():
    """``text[:room]`` עם ``room`` שלילי חותך מהסוף — שם ארוך מהתקרה היה עובר הלאה.

    השם ארוך בכוונה: בשם קצר החיתוך מהסוף משאיר מחרוזת ריקה, והבדיקה ``if not text`` שאחריו
    הייתה דוחה אותו גם בלי השמירה על ``room`` — והטסט לא היה בודק אותה.
    """
    with pytest.raises(snt.NoteTargetError):
        snt.title_with_suffix("א" * snt.MAX_NOTE_TITLE, 10 ** snt.MAX_NOTE_TITLE)


def test_the_suffix_refuses_a_number_below_two_and_an_empty_title():
    for bad in (1, 0, True, "2"):
        with pytest.raises(ValueError):
            snt.title_with_suffix("שם", bad)
    with pytest.raises(snt.NoteTargetError):
        snt.title_with_suffix("   ", 2)


def test_the_candidates_start_with_the_title_itself():
    assert snt.title_candidates("x", 1, 3) == ["x", "x (2)", "x (3)"]
    assert snt.title_candidates("x", 4, 2) == ["x (4)", "x (5)"]


def test_the_move_update_sets_the_board_and_drops_every_other_target_field():
    """הרשימה נגזרת מ-``TARGET_FIELDS`` — כמו בהעברה לארכיון — ולכן גם ``archived_at`` נמחק בהחזרה מהארכיון."""
    update = snt.board_move_update(board_id=BOARD_A)
    other = {f for kind, fields in snt.TARGET_FIELDS.items() if kind != "board" for f in fields}
    assert set(update["$unset"]) == other
    assert update["$set"] == {"board_id": BOARD_A}


def test_the_move_update_never_touches_updated_at_or_the_files_page_pin():
    update = snt.board_move_update(
        board_id=BOARD_A, title="שם (2)",
        placement={"position_x": 120, "position_y": 120, "width": 494, "height": 380, "mode": "surface"},
    )
    assert "updated_at" not in update["$set"] and "updated_at" not in update["$unset"]
    assert snt.FILES_PAGE_PIN_FIELD not in update["$set"] and snt.FILES_PAGE_PIN_FIELD not in update["$unset"]
    assert update["$set"]["title"] == "שם (2)"


def test_the_move_update_title_none_keeps_it_and_empty_drops_it():
    assert "title" not in snt.board_move_update(board_id=BOARD_A)["$set"]
    update = snt.board_move_update(board_id=BOARD_A, title="")
    assert "title" in update["$unset"] and "title" not in update["$set"]


@pytest.mark.parametrize("kwargs", [
    {"title": "  שם"},
    {"title": "x" * (snt.MAX_NOTE_TITLE + 1)},
    {"placement": {"color": "pink"}},
    {"placement": {"mode": "anchored"}},
])
def test_the_move_update_refuses_what_the_caller_should_never_send(kwargs):
    with pytest.raises(snt.NoteTargetError):
        snt.board_move_update(board_id=BOARD_A, **kwargs)


# ---------------------------------------------------------------------------
# note_boards — הפונקציה המשותפת
# ---------------------------------------------------------------------------


def _coll(*docs):
    coll = _Coll([dict(d) for d in docs])
    coll.unique_board_titles = True
    return coll


def _note(oid, board, title=None, **extra):
    doc = {"_id": oid, "user_id": USER, "board_id": board, "content": "גוף", "position_x": 900,
           "width": 260, "mode": "screen", "created_at": NOW, "updated_at": NOW}
    if title is not None:
        doc["title"] = title
    doc.update(extra)
    return doc


def _by_id(coll, oid):
    return next(d for d in coll.docs if d["_id"] == oid)


def test_a_free_title_moves_as_it_is():
    coll = _coll(_note(NOTE, BOARD_A, "שם"))
    moved = note_boards.move_note_to_board(
        coll, user_id=USER, note_id=NOTE, source_filter={"board_id": BOARD_A},
        target_board_id=BOARD_B, stored_title="שם",
    )
    assert moved.title == "שם"
    assert _by_id(coll, NOTE)["board_id"] == BOARD_B


def test_a_taken_title_gets_the_first_free_suffix():
    coll = _coll(
        _note(NOTE, BOARD_A, "שם"),
        _note("c" * 24, BOARD_B, "שם"),
        _note("d" * 24, BOARD_B, "שם (2)"),
    )
    moved = note_boards.move_note_to_board(
        coll, user_id=USER, note_id=NOTE, source_filter={"board_id": BOARD_A},
        target_board_id=BOARD_B, stored_title="שם",
    )
    assert moved.title == "שם (3)"
    assert _by_id(coll, NOTE)["title"] == "שם (3)"


def test_the_title_of_another_user_does_not_count_as_taken():
    coll = _coll(_note(NOTE, BOARD_A, "שם"), _note("c" * 24, BOARD_B, "שם", user_id=OTHER_USER))
    moved = note_boards.move_note_to_board(
        coll, user_id=USER, note_id=NOTE, source_filter={"board_id": BOARD_A},
        target_board_id=BOARD_B, stored_title="שם",
    )
    assert moved.title == "שם"


def test_a_board_full_of_suffixes_is_searched_past_the_first_batch():
    # נגזר מ-``TITLE_SUFFIX_BATCH`` ולא מוקלד: כך הבדיקה ממשיכה לעבור את גבול הסבב הראשון גם כשהמספר משתנה.
    n_taken = snt.TITLE_SUFFIX_BATCH + 8
    names = snt.title_candidates("שם", 1, n_taken)
    taken = [_note(f"{i:024x}", BOARD_B, names[i]) for i in range(n_taken)]
    coll = _coll(_note(NOTE, BOARD_A, "שם"), *taken)
    moved = note_boards.move_note_to_board(
        coll, user_id=USER, note_id=NOTE, source_filter={"board_id": BOARD_A},
        target_board_id=BOARD_B, stored_title="שם",
    )
    assert moved.title == f"שם ({n_taken + 1})"
    title_reads = [c for c in coll.calls if c[0] == "find" and isinstance(c[1].get("title"), dict)]
    assert len(title_reads) == 2, "סבב אחד לכל TITLE_SUFFIX_BATCH מועמדים"


def test_a_title_taken_between_the_read_and_the_write_is_chosen_again(monkeypatch):
    """המרוץ: השם שנבחר נתפס בלוח היעד לפני הכתיבה. האינדקס דוחה, והשם נבחר שוב מול מה שבלוח עכשיו."""
    coll = _coll(_note(NOTE, BOARD_A, "שם"))
    real_find = coll.find
    raced = []

    def racing_find(query, projection=None):
        rows = real_find(query, projection)
        if not raced and isinstance(query.get("title"), dict) and "$in" in query["title"]:
            raced.append(True)
            coll.docs.append(_note("e" * 24, BOARD_B, "שם"))  # כותב מקביל תופס את השם אחרי הקריאה
        return rows

    monkeypatch.setattr(coll, "find", racing_find)
    moved = note_boards.move_note_to_board(
        coll, user_id=USER, note_id=NOTE, source_filter={"board_id": BOARD_A},
        target_board_id=BOARD_B, stored_title="שם",
    )
    assert raced and moved.title == "שם (2)"
    assert _by_id(coll, NOTE)["board_id"] == BOARD_B


def test_a_title_that_keeps_colliding_gives_up_after_the_attempts(monkeypatch):
    coll = _coll(_note(NOTE, BOARD_A, "שם"))

    def always_taken(*a, **k):
        from pymongo.errors import DuplicateKeyError
        raise DuplicateKeyError("E11000", 11000)

    monkeypatch.setattr(coll, "find_one_and_update", always_taken)
    with pytest.raises(note_boards.BoardMoveTitleUnavailable):
        note_boards.move_note_to_board(
            coll, user_id=USER, note_id=NOTE, source_filter={"board_id": BOARD_A},
            target_board_id=BOARD_B, stored_title="שם",
        )


def test_a_duplicate_key_on_a_note_without_a_title_is_a_bug_and_raises(monkeypatch):
    """פתק בלי שם אינו באינדקס הייחודי, ולכן דחייה שלו אינה "שם תפוס" — היא עולה כמו שהיא."""
    from pymongo.errors import DuplicateKeyError

    coll = _coll(_note(NOTE, BOARD_A))

    def refuse(*a, **k):
        raise DuplicateKeyError("E11000", 11000)

    monkeypatch.setattr(coll, "find_one_and_update", refuse)
    with pytest.raises(DuplicateKeyError):
        note_boards.move_note_to_board(
            coll, user_id=USER, note_id=NOTE, source_filter={"board_id": BOARD_A},
            target_board_id=BOARD_B, stored_title=None,
        )


def test_the_write_is_conditional_on_the_source_and_reports_none_when_it_matched_nothing():
    coll = _coll(_note(NOTE, BOARD_B, "שם"))  # כבר לא בלוח המקור
    moved = note_boards.move_note_to_board(
        coll, user_id=USER, note_id=NOTE, source_filter={"board_id": BOARD_A},
        target_board_id=BOARD_B, stored_title="שם",
    )
    assert moved.doc is None
    writes = [c for c in coll.calls if c[0] == "find_one_and_update"]
    # המקום שבו הפתק נקרא — **וגם השם שנקרא**, כדי ששינוי שם מקביל לא יידרס בשם הישן
    assert writes[0][1] == {"board_id": BOARD_A, "_id": NOTE, "user_id": USER, "title": "שם"}


def _renamed_before_the_write(coll, monkeypatch, new_title):
    """לשונית אחרת משנה את השם אחרי שההעברה קראה אותו ולפני הכתיבה — פעם אחת."""
    real = coll.find_one_and_update
    done = []

    def renaming(query, update, **kw):
        if not done:
            done.append(True)
            _by_id(coll, NOTE)["title"] = new_title
        return real(query, update, **kw)

    monkeypatch.setattr(coll, "find_one_and_update", renaming)
    return done


def test_a_rename_between_the_read_and_the_write_is_kept_not_overwritten(monkeypatch):
    """הבאג מהריוויו: ההעברה כתבה את השם שקראה, ושינוי שם מלשונית אחרת אבד — בלי ש-``updated_at`` יזוז."""
    coll = _coll(_note(NOTE, BOARD_A, "ישן"))
    raced = _renamed_before_the_write(coll, monkeypatch, "חדש")
    moved = note_boards.move_note_to_board(
        coll, user_id=USER, note_id=NOTE, source_filter={"board_id": BOARD_A},
        target_board_id=BOARD_B, stored_title="ישן",
    )
    assert raced
    assert _by_id(coll, NOTE)["title"] == "חדש" and _by_id(coll, NOTE)["board_id"] == BOARD_B
    assert moved.title == "חדש" and moved.suffixed is False


def test_a_rename_to_a_name_taken_on_the_target_gets_a_suffix_of_the_new_name(monkeypatch):
    coll = _coll(_note(NOTE, BOARD_A, "ישן"), _note("c" * 24, BOARD_B, "חדש"))
    _renamed_before_the_write(coll, monkeypatch, "חדש")
    moved = note_boards.move_note_to_board(
        coll, user_id=USER, note_id=NOTE, source_filter={"board_id": BOARD_A},
        target_board_id=BOARD_B, stored_title="ישן",
    )
    assert moved.title == "חדש (2)" and moved.suffixed is True


def test_a_note_without_a_title_that_got_one_meanwhile_keeps_it(monkeypatch):
    coll = _coll(_note(NOTE, BOARD_A))
    _renamed_before_the_write(coll, monkeypatch, "שם חדש")
    moved = note_boards.move_note_to_board(
        coll, user_id=USER, note_id=NOTE, source_filter={"board_id": BOARD_A},
        target_board_id=BOARD_B, stored_title=None,
    )
    assert _by_id(coll, NOTE)["title"] == "שם חדש" and moved.title == "שם חדש"


class _DB:
    def __init__(self, coll):
        self.sticky_notes = coll


def test_the_bulk_move_keeps_one_title_per_board_and_keeps_place_and_size():
    """מחיקת לוח והחזרת יתומים: שם תפוס מקבל סיומת, והמיקום, הגודל ו-``updated_at`` לא משתנים."""
    coll = _coll(
        _note("c" * 24, BOARD_B, "רעיונות"),
        _note("d" * 24, BOARD_B, "רעיונות (2)"),
        _note(NOTE, BOARD_A, "רעיונות"),
        _note(NOTE2, BOARD_A, "אחר"),
        _note("f" * 24, BOARD_A),
    )
    unmoved = note_boards.move_notes_to_board(_DB(coll), USER, {"board_id": BOARD_A}, BOARD_B)

    assert unmoved == 0
    assert _by_id(coll, NOTE)["title"] == "רעיונות (3)"
    assert _by_id(coll, NOTE2)["title"] == "אחר"
    for oid in (NOTE, NOTE2, "f" * 24):
        doc = _by_id(coll, oid)
        assert doc["board_id"] == BOARD_B
        assert (doc["position_x"], doc["width"], doc["mode"], doc["updated_at"]) == (900, 260, "screen", NOW)
    assert "title" not in _by_id(coll, "f" * 24)


def test_two_notes_with_the_same_title_from_two_sources_both_move():
    """יתומים משני לוחות שנמחקו, עם אותו שם — רק אחד יכול לעבור בקבוצה, והשני מקבל סיומת."""
    coll = _coll(_note(NOTE, "gone-1", "שם"), _note(NOTE2, "gone-2", "שם"))
    note_boards.move_notes_to_board(_DB(coll), USER, {"board_id": {"$in": ["gone-1", "gone-2"]}}, BOARD_B)
    titles = sorted(d["title"] for d in coll.docs)
    assert titles == ["שם", "שם (2)"]
    assert all(d["board_id"] == BOARD_B for d in coll.docs)
    # **ובלי לעבור במסלול של המרוץ:** הקבוצה לוקחת כל שם פעם אחת, ולכן היא אינה נדחית באינדקס. בלי זה
    # ``update_many`` היה נעצר על הפתק השני, וכל מה שאחריו היה נקרא שוב ועובר אחד-אחד.
    assert not [c for c in coll.calls if c[0] == "find" and "_id" in c[1]]


def test_the_bulk_move_is_proportional_to_the_collisions_not_to_the_notes():
    """R8: שלושים פתקים בלי התנגשות הם ``update_many`` אחד לבעלי השם — לא שלושים כתיבות."""
    coll = _coll(*[_note(f"{i:024x}", BOARD_A, f"שם {i}") for i in range(30)])
    note_boards.move_notes_to_board(_DB(coll), USER, {"board_id": BOARD_A}, BOARD_B)
    kinds = [c[0] for c in coll.calls]
    assert kinds.count("find_one_and_update") == 0
    assert kinds.count("update_many") == 2  # בלי שם, ועם שם פנוי
    # ושום שאילתה אינה שולפת את גוף הפתקים — רק המזהה והשם, ולא "היטלה כלשהי"
    projections = [c[2] for c in coll.calls if c[0] == "find"]
    assert projections and all(p is not None and set(k for k, v in p.items() if v) <= {"_id", "title"}
                               for p in projections), projections
    assert all(d["board_id"] == BOARD_B for d in coll.docs)


def test_a_note_whose_title_was_removed_between_the_two_bulk_steps_still_moves(monkeypatch):
    """השלב הראשון מעביר פתקים בלי שם, והשני קרא עד הריוויו רק פתקים עם שם — פתק שהשם שלו נמחק בין השניים נשאר
    מאחור. עכשיו השלב השני קורא כל מה שנשאר במקור."""
    coll = _coll(_note(NOTE, BOARD_A, "שם"), _note(NOTE2, BOARD_A, "אחר"))
    real_um = coll.update_many
    first = []

    def remove_title_after_step_one(query, update):
        result = real_um(query, update)
        if not first:
            first.append(True)
            _by_id(coll, NOTE).pop("title")
        return result

    monkeypatch.setattr(coll, "update_many", remove_title_after_step_one)
    unmoved = note_boards.move_notes_to_board(_DB(coll), USER, {"board_id": BOARD_A}, BOARD_B)
    assert first and unmoved == 0
    assert all(d["board_id"] == BOARD_B for d in coll.docs)


def test_a_title_taken_during_the_bulk_move_falls_back_to_one_by_one(monkeypatch):
    coll = _coll(_note(NOTE, BOARD_A, "שם"), _note(NOTE2, BOARD_A, "אחר"))
    real_um = coll.update_many
    raced = []

    def racing_update_many(query, update):
        if "_id" in query and not raced:
            raced.append(True)
            coll.docs.insert(0, _note("e" * 24, BOARD_B, "שם"))
        return real_um(query, update)

    monkeypatch.setattr(coll, "update_many", racing_update_many)
    unmoved = note_boards.move_notes_to_board(_DB(coll), USER, {"board_id": BOARD_A}, BOARD_B)

    assert raced and unmoved == 0
    assert _by_id(coll, NOTE)["title"] == "שם (2)"
    assert _by_id(coll, NOTE)["board_id"] == BOARD_B
    assert _by_id(coll, NOTE2)["board_id"] == BOARD_B


# ---------------------------------------------------------------------------
# POST /api/sticky-notes/note/<id>/board
# ---------------------------------------------------------------------------


@pytest.fixture
def client(monkeypatch):
    c = make_client(monkeypatch, flask)
    c.db.sticky_notes.unique_board_titles = True
    c.db.note_boards.docs.extend([
        {"_id": BOARD_A, "user_id": USER, "name": "לוח א"},
        {"_id": BOARD_B, "user_id": USER, "name": "לוח ב"},
        {"_id": FOREIGN_BOARD, "user_id": OTHER_USER, "name": "של אחר"},
    ])
    return c


def _move(client, oid=NOTE, **body):
    return client.post(f"/api/sticky-notes/note/{oid}/board", json=body)


def test_moving_a_board_note_lands_it_as_a_new_note_on_the_target_board(client):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם", files_page_pinned_at=NOW))
    res = _move(client, board_id=BOARD_B, position={"x": 120, "y": 120}, size={"width": 494, "height": 380})
    body = res.get_json()

    assert res.status_code == 200, body
    assert body["ok"] is True and body["already_on_board"] is False and body["title_changed"] is False
    assert body["board"] == {"id": BOARD_B, "name": "לוח ב"}
    stored = client.db.sticky_notes.docs[0]
    assert stored["board_id"] == BOARD_B
    # מיקום, גודל ומצב של פתק חדש (הכרעת המשתמש), ו"עודכן לאחרונה" לא זז — זה אינו עריכה
    assert (stored["position_x"], stored["position_y"], stored["width"], stored["height"], stored["mode"]) == (
        120, 120, 494, 380, snt.DEFAULT_BOARD_MODE)
    assert stored["updated_at"] == NOW
    # הנעיצה לעמוד הקבצים נשארת — הפתק עדיין פתק לוח
    assert stored[snt.FILES_PAGE_PIN_FIELD] == NOW
    assert body["note"]["board_id"] == BOARD_B


def test_a_title_taken_on_the_target_board_gets_a_suffix_and_the_answer_says_so(client):
    client.db.sticky_notes.docs.extend([_note(NOTE, BOARD_A, "שם"), _note(NOTE2, BOARD_B, "שם")])
    res = _move(client, board_id=BOARD_B)
    body = res.get_json()
    assert res.status_code == 200, body
    assert body["title_changed"] is True and body["note"]["title"] == "שם (2)"


def test_missing_geometry_falls_back_to_the_creation_defaults(client):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))
    assert _move(client, board_id=BOARD_B).status_code == 200
    stored = client.db.sticky_notes.docs[0]
    assert stored["position_x"] == snt.NOTE_POSITION_X_BOUNDS[0]
    assert stored["width"] == snt.NOTE_WIDTH_BOUNDS[0]


def test_geometry_out_of_bounds_is_clamped_like_a_new_note(client):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))
    _move(client, board_id=BOARD_B, position={"x": -5, "y": 10**9}, size={"width": 5, "height": 10**6})
    stored = client.db.sticky_notes.docs[0]
    assert stored["position_x"] == snt.NOTE_POSITION_X_BOUNDS[1]
    assert stored["position_y"] == snt.NOTE_POSITION_Y_BOUNDS[2]
    assert stored["width"] == snt.NOTE_WIDTH_BOUNDS[1]
    assert stored["height"] == snt.NOTE_HEIGHT_BOUNDS[2]


def test_the_same_board_is_ok_without_a_write(client):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))
    res = _move(client, board_id=BOARD_A)
    assert res.status_code == 200
    assert res.get_json()["already_on_board"] is True
    assert not [c for c in client.db.sticky_notes.calls if c[0] == "find_one_and_update"]


@pytest.mark.parametrize("body, code", [
    ({}, "invalid_board_id"),
    ({"board_id": None}, "invalid_board_id"),
    ({"board_id": 5}, "invalid_board_id"),
    ({"board_id": ["x"]}, "invalid_board_id"),
    ({"board_id": "not-an-id"}, "invalid_board_id"),
    ({"board_id": BOARD_B, "position": [1, 2]}, "invalid_position"),
    ({"board_id": BOARD_B, "size": "big"}, "invalid_size"),
])
def test_external_input_of_the_wrong_shape_is_400_with_its_own_code(client, body, code):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))
    res = _move(client, **body)
    assert res.status_code == 400
    assert res.get_json() == {"ok": False, "error": code}
    assert client.db.sticky_notes.docs[0]["board_id"] == BOARD_A


@pytest.mark.parametrize("value", [None, 123])
def test_a_board_id_that_is_not_a_string_is_400_with_the_real_object_id(client, monkeypatch, value):
    """עם ``ObjectId`` האמיתי, ולא עם הדמה של ``make_client``: ``ObjectId(None)`` מייצר מזהה **חדש** בשקט, ו-
    ``ObjectId(123)`` זורק ``TypeError`` (נבדק ב-bson של pymongo 4.15.3). בלי בדיקת הטיפוס הראשונה הבקשה הייתה
    ממשיכה עם מזהה אקראי, או נופלת ל-500 — ולא נענית "מזהה לוח פגום"."""
    from bson import ObjectId as RealObjectId

    monkeypatch.setattr(client.api, "ObjectId", RealObjectId)
    res = _move(client, oid=str(RealObjectId()), board_id=value)
    assert res.status_code == 400
    assert res.get_json() == {"ok": False, "error": "invalid_board_id"}


def test_a_body_that_is_not_an_object_is_400(client):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))
    res = client.post(f"/api/sticky-notes/note/{NOTE}/board", json=[BOARD_B])
    assert res.status_code == 400 and res.get_json()["error"] == "invalid_payload"


def test_a_note_of_another_user_is_404(client):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם", user_id=OTHER_USER))
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 404 and res.get_json()["error"] == "note_not_found"


def test_a_board_of_another_user_is_404_and_nothing_moves(client):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))
    res = _move(client, board_id=FOREIGN_BOARD)
    assert res.status_code == 404 and res.get_json()["error"] == "board_not_found"
    assert client.db.sticky_notes.docs[0]["board_id"] == BOARD_A


def test_a_database_failure_reading_the_board_is_500_not_board_not_found(client, monkeypatch):
    """``_resolve_owned_board`` אינו הופך כשל של המסד ל"אין לוח" (R10) — "הלוח לא נמצא" על לוח שקיים היה שקר."""
    from pymongo.errors import PyMongoError

    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))

    def down(*a, **k):
        raise PyMongoError("down")

    monkeypatch.setattr(client.db.note_boards, "find_one", down)
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 500
    assert res.get_json()["error"] != "board_not_found"


@pytest.mark.parametrize("note", [
    {"_id": NOTE, "user_id": USER, "file_id": "f" * 24, "scope_id": "s", "content": "x"},
    {"_id": NOTE, "user_id": USER, "repo_name": "r", "repo_path": "a.py", "content": "x"},
])
def test_a_file_note_or_a_repo_note_does_not_move(client, note):
    client.db.sticky_notes.docs.append(dict(note))
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 400 and res.get_json()["error"] == "not_a_board_note"
    assert "board_id" not in client.db.sticky_notes.docs[0]


def test_a_full_target_board_is_refused(client, monkeypatch):
    monkeypatch.setattr(snt, "MAX_NOTES_PER_BOARD", 2)
    monkeypatch.setattr(client.api, "MAX_NOTES_PER_BOARD", 2)
    client.db.sticky_notes.docs.extend([
        _note(NOTE, BOARD_A, "שם"), _note("c" * 24, BOARD_B, "x"), _note("d" * 24, BOARD_B, "y"),
    ])
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 409
    assert res.get_json() == {"ok": False, "error": "board_full", "max": 2}
    assert client.db.sticky_notes.docs[0]["board_id"] == BOARD_A


def test_an_admin_is_exempt_from_the_board_cap(client, monkeypatch):
    monkeypatch.setattr(client.api, "MAX_NOTES_PER_BOARD", 1)
    monkeypatch.setattr(client.api, "_current_user_is_admin", lambda: True)
    client.db.sticky_notes.docs.extend([_note(NOTE, BOARD_A, "שם"), _note("c" * 24, BOARD_B, "x")])
    assert _move(client, board_id=BOARD_B).status_code == 200


def test_a_failed_count_refuses_the_move(client):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))
    client.db.sticky_notes.count_fails = True
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 409 and res.get_json()["error"] == "note_quota_unknown"


def test_restoring_from_the_archive_puts_the_note_on_the_board(client):
    client.db.sticky_notes.docs.append({
        "_id": NOTE, "user_id": USER, "archived_at": NOW, "title": "שם", "content": "x",
        "created_at": NOW, "updated_at": NOW, "width": 300,
    })
    res = _move(client, board_id=BOARD_B, position={"x": 80, "y": 80}, size={"width": 200, "height": 160})
    body = res.get_json()
    assert res.status_code == 200, body
    stored = client.db.sticky_notes.docs[0]
    assert "archived_at" not in stored
    assert stored["board_id"] == BOARD_B and stored["mode"] == snt.DEFAULT_BOARD_MODE
    assert (stored["width"], stored["height"]) == (200, 160)
    assert body["note"]["archived_at"] is None


def test_restoring_counts_the_user_cap_with_active_notes_only(client, monkeypatch):
    """פתק בארכיון אינו נספר בתקרת המשתמש, ולכן השחזור בודק אותה — ובלי פטור, כי המשתמש אינו אדמין."""
    monkeypatch.setattr(client.api, "MAX_NOTES_PER_USER", 2)
    client.db.sticky_notes.docs.extend([
        {"_id": NOTE, "user_id": USER, "archived_at": NOW, "title": "שם", "content": "x"},
        _note("c" * 24, BOARD_A, "x"), _note("d" * 24, BOARD_A, "y"),
        {"_id": "e" * 24, "user_id": USER, "archived_at": NOW, "title": "ארכיון", "content": "x"},
    ])
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 409
    assert res.get_json() == {"ok": False, "error": "note_quota_exceeded", "max": 2}
    assert "archived_at" in client.db.sticky_notes.docs[0]


def test_moving_a_board_note_does_not_count_the_user_cap(client, monkeypatch):
    """העברה מלוח ללוח אינה מוסיפה פתק פעיל, ולכן תקרת המשתמש אינה רלוונטית לה."""
    monkeypatch.setattr(client.api, "MAX_NOTES_PER_USER", 1)
    client.db.sticky_notes.docs.extend([_note(NOTE, BOARD_A, "שם"), _note("c" * 24, BOARD_A, "x")])
    assert _move(client, board_id=BOARD_B).status_code == 200


def test_threads_and_reminders_are_not_touched(client):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))
    client.db.note_reminders.docs.append({"user_id": USER, "note_id": NOTE, "board_id": BOARD_A})
    assert _move(client, board_id=BOARD_B).status_code == 200
    assert client.db._threads.calls == []
    assert client.db.note_reminders.docs == [{"user_id": USER, "note_id": NOTE, "board_id": BOARD_A}]


def _race(client, monkeypatch, change):
    coll = client.db.sticky_notes
    real = coll.find_one_and_update

    def racing(query, update, **kw):
        change(coll)
        return real(query, update, **kw)

    monkeypatch.setattr(coll, "find_one_and_update", racing)


def test_a_note_deleted_between_the_read_and_the_write_is_404(client, monkeypatch):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))
    _race(client, monkeypatch, lambda coll: coll.docs.clear())
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 404 and res.get_json()["error"] == "note_not_found"


def test_a_note_archived_between_the_read_and_the_write_is_409_note_archived(client, monkeypatch):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))

    def archive(coll):
        coll.docs[0].pop("board_id")
        coll.docs[0]["archived_at"] = NOW

    _race(client, monkeypatch, archive)
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 409 and res.get_json()["error"] == "note_archived"


def test_a_note_moved_elsewhere_between_the_read_and_the_write_is_409(client, monkeypatch):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))
    _race(client, monkeypatch, lambda coll: coll.docs[0].update(board_id="9" * 24))
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 409 and res.get_json()["error"] == "note_moved_elsewhere"


def test_a_note_moved_to_the_same_target_meanwhile_is_already_on_board(client, monkeypatch):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))
    _race(client, monkeypatch, lambda coll: coll.docs[0].update(board_id=BOARD_B))
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 200 and res.get_json()["already_on_board"] is True


def test_a_rename_meanwhile_is_not_reported_as_a_taken_title(client, monkeypatch):
    """``title_changed`` אומר "קיבל סיומת", ולא "שונה ממה שנקרא" — שם ששונה בלשונית אחרת אינו שם תפוס."""
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "ישן"))
    _renamed_before_the_write(client.db.sticky_notes, monkeypatch, "חדש")
    res = _move(client, board_id=BOARD_B)
    body = res.get_json()
    assert res.status_code == 200, body
    assert body["note"]["title"] == "חדש" and body["title_changed"] is False


def test_a_note_returned_and_archived_again_meanwhile_is_not_restored(client, monkeypatch):
    """השחזור מותנה ב-``archived_at`` שנקרא: פתק שהוחזר ממקום אחר והועבר לארכיון שוב נשאר בארכיון."""
    later = NOW + dt.timedelta(minutes=5)
    client.db.sticky_notes.docs.append(
        {"_id": NOTE, "user_id": USER, "archived_at": NOW, "title": "שם", "content": "x"})
    _race(client, monkeypatch, lambda coll: coll.docs[0].update(archived_at=later))
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 409 and res.get_json()["error"] == "note_moved_elsewhere"
    assert client.db.sticky_notes.docs[0]["archived_at"] == later and "board_id" not in client.db.sticky_notes.docs[0]


def test_a_failed_event_does_not_turn_a_written_move_into_a_failure(client, monkeypatch):
    client.db.sticky_notes.docs.append(_note(NOTE, BOARD_A, "שם"))

    def broken(*a, **k):
        raise RuntimeError("emit down")

    monkeypatch.setattr(client.api, "emit_event", broken)
    res = _move(client, board_id=BOARD_B)
    assert res.status_code == 200
    assert client.db.sticky_notes.docs[0]["board_id"] == BOARD_B
