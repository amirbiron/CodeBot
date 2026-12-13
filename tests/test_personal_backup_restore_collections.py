"""שחזור אוספים וקבצים מגיבוי — מה שהגיבוי שמר חוזר, ומה שלא חזר נכתב בסיכום.

עד דצמבר 2026:

- אוסף מאורכב חזר כאוסף רגיל, בלי הסדר ובלי התיקיות שלו, ופריט חזר בלי תיקייה, תגיות, נעיצה וסדר — אף
  שהייצוא שמר את כולם.
- אוסף שהיצירה שלו נדחתה (תקרת 100 האוספים) ופריטים שההוספה שלהם נדחתה נעלמו בלי שורה בסיכום, ותגית
  פסולה אחת הפילה את כל הפריטים של האוסף.
- ``save_code_snippet`` ו-``save_large_file`` מחזירות ``False`` בכשל ולא זורקות (K11), והשחזור ספר קובץ שלא נשמר
  כמשוחזר.

``CollectionsManager`` מוחלף כאן בדמה שרושמת את הקריאות: מה שנבדק הוא מה השחזור **מעביר** למנהל, ומה הוא
עושה עם התשובה שלו. מול המנהל האמיתי ומונגו אמיתי — ``tests/test_personal_backup_restore_mongo.py``.
"""

from __future__ import annotations

import zipfile
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import database.collections_manager as cm
from services.personal_backup_service import PersonalBackupService, _ZipReadBudget

USER = 7

#: הבדיקה האמיתית של התגיות, שנלכדת **לפני** שהפיקסצ'ר מחליף את ``CollectionsManager`` בדמה.
_REAL_VALIDATE_TAGS = cm.CollectionsManager._validate_tags


class _FakeManager:
    """מה שהשחזור קורא מ-``CollectionsManager`` — עם התשובות שהטסט קובע."""

    existing: list = []
    list_answer: dict | None = None
    create_answer: dict | None = None
    add_answer: dict | None = None
    folder_refused: set = set()

    def __init__(self, raw_db):
        self.calls = []
        _FakeManager.last = self

    def list_collections(self, user_id, limit=500, include_archived=False):
        return self.list_answer or {"ok": True, "collections": list(self.existing)}

    def create_collection(self, **kwargs):
        self.calls.append(("create", kwargs))
        answer = self.create_answer or {"ok": True, "collection": {"id": f"new-{kwargs['name']}"}}
        return answer

    def update_collection(self, user_id, collection_id, **fields):
        self.calls.append(("update", collection_id, fields))
        return {"ok": True}

    def create_folder(self, user_id, collection_id, name, icon=None):
        self.calls.append(("folder", collection_id, name, icon))
        if name in self.folder_refused:
            return {"ok": False, "error": "מקסימום תיקיות"}
        return {"ok": True}

    def add_items(self, user_id, collection_id, items):
        self.calls.append(("add", collection_id, items))
        return self.add_answer or {"ok": True, "added": len(items)}

    def _validate_tags(self, tags):
        return _REAL_VALIDATE_TAGS(self, tags)


@pytest.fixture
def manager(monkeypatch):
    monkeypatch.setattr(cm, "CollectionsManager", _FakeManager)
    _FakeManager.existing = []
    _FakeManager.list_answer = None
    _FakeManager.create_answer = None
    _FakeManager.add_answer = None
    _FakeManager.folder_refused = set()
    return _FakeManager


def _restore(data):
    errors: list[str] = []
    service = PersonalBackupService(SimpleNamespace(db=object()))
    result = service._restore_collections(USER, data, errors)
    return result, errors, _FakeManager.last.calls


def _calls(calls, kind):
    return [call for call in calls if call[0] == kind]


def test_an_archived_collection_comes_back_archived_in_its_order_with_its_folders(manager):
    data = {"collections": [{
        "id": "old", "name": "ישן", "is_archived": True, "sort_order": 4, "mode": "manual",
        "folders": [{"name": "שני", "icon": "📂", "sort_order": 2}, {"name": "ראשון", "icon": "📁", "sort_order": 1}],
    }], "items": []}
    (collections, _items), errors, calls = _restore(data)

    assert (collections, errors) == (1, [])
    [create] = _calls(calls, "create")
    assert create[1]["sort_order"] == 4
    assert "rules" not in create[1]  # אין היום אוסף חכם במוצר
    assert _calls(calls, "update") == [("update", "new-ישן", {"is_archived": True})]
    assert [(c[2], c[3]) for c in _calls(calls, "folder")] == [("ראשון", "📁"), ("שני", "📂")]


def test_items_come_back_with_their_folder_tags_pin_and_order(manager):
    tag = sorted(cm.ALLOWED_TAGS)[0]
    data = {
        "collections": [{"id": "old", "name": "אוסף", "folders": [{"name": "תיקייה", "sort_order": 1}]}],
        "items": [{
            "_collection_id": "old", "source": "large", "file_name": "a.py", "note": "הערה", "folder": "תיקייה",
            "tags": [tag], "pinned": True, "custom_order": 3, "workspace_state": "done",
        }],
    }
    (_c, items), errors, calls = _restore(data)

    assert (items, errors) == (1, [])
    [(_, cid, [item])] = _calls(calls, "add")
    assert cid == "new-אוסף"
    assert item == {"source": "large", "file_name": "a.py", "note": "הערה", "folder": "תיקייה", "tags": [tag],
                    "pinned": True, "custom_order": 3}


def test_the_work_state_comes_back_only_in_the_workspace_collection(manager):
    name = cm.WORKSPACE_COLLECTION_NAME
    manager.existing = [{"id": "ws-id", "name": name, "folders": []}]
    data = {
        "collections": [{"id": "old-ws", "name": name}],
        "items": [{"_collection_id": "old-ws", "file_name": "a.py", "workspace_state": "in_progress"}],
    }
    _result, errors, calls = _restore(data)

    assert errors == []
    [(_, cid, [item])] = _calls(calls, "add")
    assert cid == "ws-id"
    assert item["workspace_state"] == "in_progress"
    assert _calls(calls, "create") == []  # שולחן העבודה כבר קיים — אינו נוצר ואינו משתנה


def test_an_item_whose_folder_is_missing_goes_to_the_root_with_a_line(manager):
    manager.existing = [{"id": "kept", "name": "אוסף", "folders": [{"name": "קיימת"}]}]
    data = {
        "collections": [{"id": "old", "name": "אוסף"}],
        "items": [
            {"_collection_id": "old", "file_name": "a.py", "folder": "קיימת"},
            {"_collection_id": "old", "file_name": "b.py", "folder": "אחרת"},
        ],
    }
    _result, errors, calls = _restore(data)

    [(_, _cid, items)] = _calls(calls, "add")
    assert [item.get("folder") for item in items] == ["קיימת", None]
    assert errors == ["1 פריטים באוסף 'אוסף' חזרו לשורש האוסף: התיקייה שלהם אינה קיימת בו"]


def test_bad_tags_drop_only_the_tags_of_that_item(manager):
    tag = sorted(cm.ALLOWED_TAGS)[0]
    data = {
        "collections": [{"id": "old", "name": "אוסף"}],
        "items": [
            {"_collection_id": "old", "file_name": "a.py", "tags": [tag]},
            {"_collection_id": "old", "file_name": "b.py", "tags": ["לא תגית"]},
        ],
    }
    (_c, items), errors, calls = _restore(data)

    [(_, _cid, sent)] = _calls(calls, "add")
    assert [item.get("tags") for item in sent] == [[tag], None]
    assert items == 2
    assert errors == [
        "התגיות מהגיבוי של 1 פריטים באוסף 'אוסף' פסולות, ולא שוחזרו: "
        "פריט חדש נוסף בלי תגיות, ופריט שכבר היה באוסף שומר את התגיות שלו"
    ]


def test_a_refused_collection_is_reported(manager):
    manager.create_answer = {"ok": False, "error": "user has reached limit 100"}
    data = {"collections": [{"id": "old", "name": "אוסף"}], "items": [{"_collection_id": "old", "file_name": "a.py"}]}
    (collections, items), errors, calls = _restore(data)

    assert (collections, items) == (0, 0)
    assert errors == ["האוסף 'אוסף' לא שוחזר: user has reached limit 100"]
    assert _calls(calls, "add") == []


def test_refused_items_are_reported(manager):
    manager.add_answer = {"ok": False, "error": "חרגת מהמגבלה"}
    data = {"collections": [{"id": "old", "name": "אוסף"}], "items": [{"_collection_id": "old", "file_name": "a.py"}]}
    (_c, items), errors, _calls_ = _restore(data)

    assert items == 0
    assert errors == ["הפריטים של האוסף 'אוסף' לא שוחזרו: חרגת מהמגבלה"]


def test_a_refused_folder_is_reported(manager):
    manager.folder_refused = {"ב"}
    data = {"collections": [{"id": "old", "name": "אוסף", "folders": [{"name": "א"}, {"name": "ב"}]}], "items": []}
    _result, errors, _calls_ = _restore(data)

    assert errors == ["התיקייה 'ב' באוסף 'אוסף' לא שוחזרה: מקסימום תיקיות"]


def test_items_that_cannot_be_restored_are_counted_in_the_summary(manager):
    data = {
        "collections": [{"id": "old", "name": "אוסף"}],
        "items": [
            "not an item",
            {"_collection_id": "nowhere", "file_name": "x.py"},
            {"_collection_id": "old", "file_name": ""},
            {"_collection_id": "old", "file_name": "a.py"},
        ],
    }
    (_c, items), errors, calls = _restore(data)

    [(_, _cid, sent)] = _calls(calls, "add")
    assert [item["file_name"] for item in sent] == ["a.py"]
    assert errors == [
        "דילגתי על 1 רשומות פריט פגומות באוספים",
        "דילגתי על 1 פריטים שהאוסף שלהם אינו בגיבוי",
        "דילגתי על 1 פריטים באוסף 'אוסף': אין להם שם קובץ",
    ]


def test_an_id_that_is_not_a_string_does_not_stop_the_restore(manager):
    """עד דצמבר 2026 מזהה שאינו hashable (רשימה, מגיבוי שנערך ביד) זרק ``TypeError`` מחוץ ל-``try`` של כל רשומה —
    ו-``restore_user_data`` אינו עוטף את השלב הזה, ולכן הסימניות, הלוחות והפתקים לא שוחזרו בכלל."""
    data = {
        "collections": [{"id": ["old"], "name": "מזהה פגום"}, {"id": "ok", "name": "תקין"}],
        "items": [
            {"_collection_id": ["old"], "file_name": "a.py"},
            {"_collection_id": "ok", "file_name": "b.py"},
        ],
    }
    (collections, items), errors, calls = _restore(data)

    assert collections == 2  # האוסף נוצר; רק הפריטים שלו אינם ממופים אליו
    [(_, cid, sent)] = _calls(calls, "add")
    assert (cid, [item["file_name"] for item in sent]) == ("new-תקין", ["b.py"])
    assert errors == ["דילגתי על 1 רשומות פריט פגומות באוספים"]


def test_lists_that_are_not_lists_are_reported_instead_of_stopping_the_restore(manager):
    (collections, items), errors, calls = _restore({"collections": 5, "items": {"a": 1}})

    assert (collections, items, calls) == (0, 0, [])
    assert errors == [
        "רשימת האוספים בגיבוי פגומה, והאוספים לא שוחזרו",
        "רשימת הפריטים של האוספים בגיבוי פגומה, והפריטים לא שוחזרו",
    ]
    # חסרות לגמרי (גיבוי בלי אוספים) — אין מה לדווח.
    assert _restore({})[1] == []


def test_a_collection_already_in_the_account_is_found_by_its_id_even_after_a_rename(manager):
    """שחזור לאותו חשבון אחרי שינוי שם: האוסף נמצא לפי המזהה, ואינו נוצר שוב בשם הישן."""
    manager.existing = [{"id": "same", "name": "שם חדש"}]
    data = {"collections": [{"id": "same", "name": "ישן"}], "items": [{"_collection_id": "same", "file_name": "a.py"}]}
    (collections, _items), errors, calls = _restore(data)

    assert (collections, errors, _calls(calls, "create")) == (0, [], [])
    assert [(cid, [i["file_name"] for i in sent]) for _, cid, sent in _calls(calls, "add")] == [("same", ["a.py"])]


def test_a_collection_matched_by_id_is_not_taken_by_name_by_one_that_comes_first(manager):
    """האוסף שהמזהה שלו בחשבון נתפס **לפני** הלולאה. בלי זה, אוסף אחר מהגיבוי באותו שם שבא קודם בסדר היה נתפס אליו
    לפי השם — והפריטים של שני אוספים שונים היו נכתבים לאחד, כמו שקרה עד דצמבר 2026."""
    manager.existing = [{"id": "same", "name": "ישן"}]
    data = {
        "collections": [{"id": "x", "name": "ישן"}, {"id": "same", "name": "ישן"}],
        "items": [{"_collection_id": "x", "file_name": "a.py"}, {"_collection_id": "same", "file_name": "b.py"}],
    }
    (collections, _items), errors, calls = _restore(data)

    assert collections == 1 and [c[1]["name"] for c in _calls(calls, "create")] == ["ישן"]
    assert sorted((cid, [i["file_name"] for i in sent]) for _, cid, sent in _calls(calls, "add")) == [
        ("new-ישן", ["a.py"]), ("same", ["b.py"]),
    ]
    assert errors == ["האוסף 'ישן' שוחזר כאוסף נפרד: לא ברור לאיזה מהאוספים בשם הזה בחשבון הוא שייך"]


def test_a_name_that_matches_more_than_one_collection_restores_a_separate_collection(manager):
    """הכרעת המשתמש (דצמבר 2026): כשלא ברור לאיזה אוסף בשם הזה — אוסף נפרד ושורה בסיכום, לא ניחוש."""
    manager.existing = [{"id": "a", "name": "פרויקט"}, {"id": "b", "name": "פרויקט"}]
    data = {"collections": [{"id": "x", "name": "פרויקט"}], "items": [{"_collection_id": "x", "file_name": "a.py"}]}
    (collections, _items), errors, calls = _restore(data)

    assert collections == 1 and [c[1]["name"] for c in _calls(calls, "create")] == ["פרויקט"]
    assert [cid for _, cid, _sent in _calls(calls, "add")] == ["new-פרויקט"]
    assert errors == ["האוסף 'פרויקט' שוחזר כאוסף נפרד: לא ברור לאיזה מהאוספים בשם הזה בחשבון הוא שייך"]


def test_two_backup_collections_with_one_name_do_not_merge_into_one(manager):
    manager.existing = [{"id": "a", "name": "פרויקט"}]
    data = {"collections": [{"id": "x", "name": "פרויקט"}, {"id": "y", "name": "פרויקט"}], "items": [
        {"_collection_id": "x", "file_name": "a.py"}, {"_collection_id": "y", "file_name": "b.py"},
    ]}
    (_c, _i), errors, calls = _restore(data)

    assert sorted((cid, [i["file_name"] for i in sent]) for _, cid, sent in _calls(calls, "add")) == [
        ("a", ["a.py"]), ("new-פרויקט", ["b.py"]),
    ]
    assert errors == ["האוסף 'פרויקט' שוחזר כאוסף נפרד: לא ברור לאיזה מהאוספים בשם הזה בחשבון הוא שייך"]


def test_a_collection_id_repeated_in_the_backup_is_reported(manager):
    data = {"collections": [{"id": "x", "name": "ראשון"}, {"id": "x", "name": "שני"}], "items": []}
    (collections, _i), errors, calls = _restore(data)

    assert collections == 1 and [c[1]["name"] for c in _calls(calls, "create")] == ["ראשון"]
    assert errors == ["דילגתי על האוסף 'שני': המזהה שלו מופיע בגיבוי יותר מפעם אחת"]


def test_a_malformed_collection_reference_is_not_rescued_by_the_other_key(manager):
    """``_collection_id`` קיים ופגום — רשומה פגומה, ולא נפילה ל-``collection_id`` ושחזור לאוסף אחר בשקט. ומזהה שאין
    בו אלא רווחים אינו מזהה."""
    data = {"collections": [{"id": "ok", "name": "אוסף"}, {"id": "   ", "name": "רווחים"}], "items": [
        {"_collection_id": ["x"], "collection_id": "ok", "file_name": "a.py"},
        {"_collection_id": "   ", "file_name": "b.py"},
        {"collection_id": "ok", "file_name": "c.py"},
    ]}
    (_c, _i), errors, calls = _restore(data)

    [(_, cid, sent)] = _calls(calls, "add")
    assert (cid, [item["file_name"] for item in sent]) == ("new-אוסף", ["c.py"])
    assert errors == ["דילגתי על 2 רשומות פריט פגומות באוספים"]


def test_collections_restored_without_the_existing_list_are_reported(manager):
    """``list_collections`` תופס בעצמו ומחזיר ``ok: False``. בלי הרשימה כל אוסף נוצר מחדש, ואוסף שכבר קיים יוכפל — עד
    דצמבר 2026 זה קרה בלי שורה בסיכום, והמשתמש מצא כפילויות בלי לדעת למה."""
    manager.list_answer = {"ok": False, "collections": [], "count": 0}
    data = {"collections": [{"id": "a", "name": "ראשון"}, {"id": "b", "name": "שני"}], "items": []}
    (collections, _items), errors, _calls_ = _restore(data)

    assert collections == 2
    assert errors == [
        "לא הצלחתי לקרוא את האוספים שכבר בחשבון, ולכן 2 אוספים מהגיבוי שוחזרו כאוספים חדשים "
        "— ייתכן שחלקם כפולים לאוספים שכבר היו"
    ]


def test_items_of_a_refused_collection_are_covered_by_its_line_only(manager):
    manager.create_answer = {"ok": False, "error": "user has reached limit 100"}
    data = {"collections": [{"id": "old", "name": "אוסף"}], "items": [{"_collection_id": "old", "file_name": "a.py"}]}
    _result, errors, _calls_ = _restore(data)

    assert errors == ["האוסף 'אוסף' לא שוחזר: user has reached limit 100"]


def test_items_that_add_items_could_not_write_are_reported(manager):
    manager.add_answer = {"ok": True, "added": 1, "updated": 0, "failed": 2}
    data = {"collections": [{"id": "old", "name": "אוסף"}],
            "items": [{"_collection_id": "old", "file_name": f"{n}.py"} for n in "abc"]}
    (_c, items), errors, _calls_ = _restore(data)

    assert items == 1
    assert errors == ["2 פריטים באוסף 'אוסף' לא נכתבו"]


def test_a_folder_without_a_name_is_reported(manager):
    data = {"collections": [{"id": "old", "name": "אוסף", "folders": [{"name": "  "}, {"name": "תקינה"}]}], "items": []}
    _result, errors, calls = _restore(data)

    assert [c[2] for c in _calls(calls, "folder")] == ["תקינה"]
    assert errors == ["דילגתי על תיקייה בלי שם באוסף 'אוסף'"]


def test_a_null_custom_order_is_restored_and_a_missing_one_is_left_alone(manager):
    data = {"collections": [{"id": "old", "name": "אוסף"}], "items": [
        {"_collection_id": "old", "file_name": "a.py", "custom_order": None},
        {"_collection_id": "old", "file_name": "b.py"},
        {"_collection_id": "old", "file_name": "c.py", "custom_order": True},
    ]}
    _result, _errors, calls = _restore(data)

    [(_, _cid, sent)] = _calls(calls, "add")
    assert ("custom_order" in sent[0], sent[0].get("custom_order")) == (True, None)
    assert "custom_order" not in sent[1]
    assert "custom_order" not in sent[2]  # ``bool`` אינו סדר


# -- קבצים: שמירה שנכשלה ---------------------------------------------------------


def _zip(**members):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, content in members.items():
            zf.writestr(name, content)
    buffer.seek(0)
    return zipfile.ZipFile(buffer)


def test_a_regular_file_that_did_not_save_is_not_counted():
    db = MagicMock()
    db.get_file.return_value = None
    db.save_code_snippet.return_value = False
    errors: list[str] = []
    with _zip(**{"files/a.py": "print(1)\n"}) as zf:
        count = PersonalBackupService(db)._restore_regular_files(
            zf, USER, [{"file_name": "a.py"}], False, errors, budget=_ZipReadBudget(10**7)
        )

    assert count == 0
    assert errors == ["שמירת הקובץ a.py נכשלה"]


def test_a_large_file_that_did_not_save_is_not_counted():
    db = MagicMock()
    db.get_large_file.return_value = None
    db.save_large_file.return_value = False
    errors: list[str] = []
    with _zip(**{"large_files/big.txt": "x" * 10}) as zf:
        count = PersonalBackupService(db)._restore_large_files(
            zf, USER, [{"file_name": "big.txt"}], False, errors, budget=_ZipReadBudget(10**7)
        )

    assert count == 0
    assert errors == ["שמירת הקובץ הגדול big.txt נכשלה"]


def test_a_file_that_saved_is_counted():
    db = MagicMock()
    db.get_file.return_value = None
    db.save_code_snippet.return_value = True
    errors: list[str] = []
    with _zip(**{"files/a.py": "print(1)\n"}) as zf:
        count = PersonalBackupService(db)._restore_regular_files(
            zf, USER, [{"file_name": "a.py"}], False, errors, budget=_ZipReadBudget(10**7)
        )

    assert (count, errors) == (1, [])
