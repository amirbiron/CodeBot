"""הדף של "הגרסה האחרונה לכל קובץ" — ההיטלה לפני המיון, והקוד לא נכנס למיון.

**הבעיה.** חמש מתודות ב-``database/repository.py`` בחרו את הגרסה האחרונה של כל קובץ (``$sort`` לפי
``file_name`` ו-``version``, ואחריו ``$group`` עם ``$first`` של ``$$ROOT``), ואז **מיינו שוב** — לפי
``updated_at``, או לפי שדה המועדפים — **לפני ההיטלה**. המיון השני חוסם בזיכרון, ומונגו מאחדת לתוכו
את ה-``$skip`` וה-``$limit`` שאחריו, כך שהוא החזיק ``skip + limit`` מסמכים מלאים, עם הקוד. באשכול
Flex התקרה היא 32MB ו-``allowDiskUse`` לא חל; מעליה שגיאה 292, והמתודות מחזירות ריק — "אין קבצים".

**מה נבדק כאן, בלי מסד:** הצינור **שנשלח בפועל** לדרייבר, דרך המתודה הציבורית — ההיטלה לפני המיון
האחרון ובלי שדה כבד, שדה מיון שהקורא לא ביקש שנשאר למיון ויורד אחריו, ובמסלול הכבד (היטלה שמביאה
``code``) — שהקוד נשלף ב-``find`` אחרי העימוד, בסדר של העמוד. מה שהמסד עושה עם זה — כמה בייטים
המיון מחזיק — נמדד ב-explain ב-``tests/test_repository_latest_page_mongo.py``.
"""

from __future__ import annotations

import pytest

from database.repository import Repository, _HEAVY_FIELDS_EXCLUDE_PROJECTION


class _Collection:
    """מקליטה כל צינור וכל ``find``. ``aggregate`` מחזיר את ``heads``, ו-``find`` את ``found``.

    **לא ``docs``:** ל-``get_favorites`` יש מסלול מהיר לסטאבים שמחזיקים רשימה בשם הזה, והוא עוקף את
    ``aggregate`` לגמרי — כלומר הבדיקה הייתה עוברת בלי לבדוק דבר.
    """

    def __init__(self, heads=None, found=None):
        self.pipelines: list[list] = []
        self.finds: list[tuple] = []
        self.heads = list(heads or [])
        self.found = list(found or [])

    def aggregate(self, pipeline, **_kwargs):
        self.pipelines.append(list(pipeline))
        return list(self.heads)

    def find(self, flt, projection=None):
        self.finds.append((flt, projection))
        return list(self.found)


class _Manager:
    def __init__(self, collection):
        self.collection = collection


def _repo(**kwargs):
    collection = _Collection(**kwargs)
    return Repository(_Manager(collection)), collection


_HEAVY_CODE = {"file_name": 1, "tags": 1, "code": 1, "_id": 1}

#: חמשת הקוראים, דרך המתודות הציבוריות — כמו שהבוט, הוובאפ וה-MCP קוראים להן.
CALLERS = {
    "get_user_files": lambda r: r.get_user_files(7, 1000),
    "get_user_files+code (גיבוי Drive)": lambda r: r.get_user_files(7, 1000, projection=_HEAVY_CODE),
    "get_user_files_by_repo": lambda r: r.get_user_files_by_repo(7, "repo:me/proj", 1, 500),
    "search_code": lambda r: r.search_code(7, "def", limit=1000),
    "get_user_file_names": lambda r: r.get_user_file_names(7, 1000),
    "get_favorites": lambda r: r.get_favorites(7, limit=1000),
}


def _stage_names(pipeline):
    return [next(iter(stage)) for stage in pipeline]


@pytest.mark.parametrize("call", list(CALLERS.values()), ids=list(CALLERS))
def test_every_latest_list_projects_before_the_sort_that_pages_it(call):
    """המיון האחרון — זה שמחזיק ``skip + limit`` מסמכים — בא אחרי ``$project``, וה-``$project``
    הזה אינו מביא שדה כבד. נופל על הסדר הקודם (``$sort`` ואז ``$project``) בכל אחד מהקוראים."""
    r, collection = _repo(heads=[{"_id": 1, "updated_at": 0, "favorited_at": 0}])
    call(r)

    pipeline = collection.pipelines[0]
    names = _stage_names(pipeline)
    last_sort = len(names) - 1 - names[::-1].index("$sort")
    projects = [i for i, name in enumerate(names) if name == "$project"]
    assert projects and projects[0] < last_sort, names
    before_sort = pipeline[projects[0]]["$project"]
    assert not any(before_sort.get(field) for field in _HEAVY_FIELDS_EXCLUDE_PROJECTION), before_sort


@pytest.mark.parametrize("call", [CALLERS["get_user_files+code (גיבוי Drive)"], CALLERS["get_favorites"]],
                         ids=["get_user_files+code", "get_favorites"])
def test_a_heavy_answer_is_fetched_after_the_page_in_the_order_of_the_page(call):
    """היטלה שמביאה ``code``: הצינור מחזיר רק מזהים בסדר העמוד, וה-``find`` שאחריו מביא את הקוד.
    ``find`` עם ``$in`` אינו מבטיח סדר, ולכן התשובה מסודרת לפי העמוד; ומזהה שה-``find`` לא החזיר —
    נמחק בין השלבים — פשוט אינו בתשובה."""
    heads = [{"_id": 3}, {"_id": 1}, {"_id": 2}]
    found = [{"_id": 2, "code": "b"}, {"_id": 1, "code": "a"}]  # בלי 3, ובסדר אחר
    r, collection = _repo(heads=heads, found=found)

    rows = call(r)

    assert [row["_id"] for row in rows] == [1, 2]
    [(flt, projection)] = collection.finds
    assert flt["_id"] == {"$in": [3, 1, 2]}
    assert flt["user_id"] == 7 and flt["is_active"] is True, "המסנן חל שוב בשלב השני"
    assert projection.get("code") == 1


def test_the_favorites_second_step_still_asks_for_favorites():
    """``match`` כולו חל שוב, ולא רק המשתמש: קובץ שהוסר מהמועדפים בין השלבים אינו חוזר."""
    r, collection = _repo(heads=[{"_id": 1}], found=[])
    r.get_favorites(7, language="python", limit=10)

    [(flt, _projection)] = collection.finds
    assert flt["is_favorite"] is True and flt["programming_language"] == "python"


def test_without_heads_there_is_no_second_query():
    r, collection = _repo(heads=[])
    assert r.get_user_files(7, 10, projection=_HEAVY_CODE) == []
    assert collection.finds == []


def test_a_sort_key_the_caller_did_not_ask_for_is_kept_for_the_sort_and_dropped_after():
    """``batch_commands`` מבקש ``{"file_name": 1}`` בלבד. בלי ``updated_at`` לפני המיון הוא היה ממיין
    לפי שדה חסר — סדר שרירותי, ועם ``$limit`` גם קבוצה אחרת של קבצים. השדה יורד אחרי ה-``$limit``,
    כדי שהתשובה תהיה מה שהייתה."""
    r, collection = _repo()
    r.get_user_files(7, 10, projection={"file_name": 1})

    pipeline = collection.pipelines[0]
    names = _stage_names(pipeline)
    project = pipeline[names.index("$project")]["$project"]
    assert project.get("updated_at") == 1
    assert names[-1] == "$unset" and pipeline[-1]["$unset"] == ["updated_at"]
    assert names.index("$limit") < names.index("$unset")


@pytest.mark.parametrize(("projection", "kept", "helpers"), [
    ({"file_name": 1}, {"file_name": 1, "updated_at": 1}, ["updated_at"]),
    ({"file_name": 1, "updated_at": 1}, {"file_name": 1, "updated_at": 1}, []),
    ({"code": 0, "updated_at": 0}, {"code": 0}, ["updated_at"]),
    ({"code": 0}, {"code": 0}, []),
    ({"_id": 0, "file_name": 1}, {"_id": 0, "file_name": 1, "updated_at": 1}, ["updated_at"]),
], ids=["include-בלי", "include-עם", "exclude-שמוריד", "exclude-שמשאיר", "בלי-_id"])
def test_keep_sort_keys(projection, kept, helpers):
    from database.repository import _keep_sort_keys

    assert _keep_sort_keys(projection, {"updated_at": -1}) == (kept, helpers)


# ------------------------------------------------- איפה ההיטלה, לפי ה-match (שגיאה 292, 28.11.2026)

#: הקוראים שה-``match`` שלהם אינו מתקפל ל-``DISTINCT_SCAN``: ``$text``, שפה, תגית ריפו ומועדפים.
#: ``get_favorites`` מביא ``code``, ולכן הצינור שלו הוא שלב א של ``_latest_per_file_rows``.
NOT_FOLDING = {
    "search_code ($text)": lambda r: r.search_code(7, "def", limit=1000),
    "search_code ($text + שפה)": lambda r: r.search_code(7, "def", programming_language="python", limit=1000),
    "search_code (שפה בלבד)": lambda r: r.search_code(7, "", programming_language="python", limit=1000),
    "get_user_files_by_repo": CALLERS["get_user_files_by_repo"],
    "get_favorites": CALLERS["get_favorites"],
}

#: הקוראים שה-``match`` שלהם הוא ``user_id`` ו-``is_active`` בלבד.
FOLDING = {
    "get_user_files": CALLERS["get_user_files"],
    "get_user_files+code (גיבוי Drive)": CALLERS["get_user_files+code (גיבוי Drive)"],
    "get_user_file_names": CALLERS["get_user_file_names"],
}


@pytest.mark.parametrize("call", list(NOT_FOLDING.values()), ids=list(NOT_FOLDING))
def test_a_match_that_does_not_fold_is_projected_before_the_sort_that_picks_the_latest(call):
    """``$match`` ← ``$project`` ← ``$sort``. בסדר הקודם — ``$match`` ← ``$sort`` ← ``$group`` ← ``$project`` —
    המיון שבוחר את הגרסה האחרונה קיבל את כל הגרסאות המתאימות עם הקוד, וב-``$text`` זה היה שגיאה 292
    בהצעות החיפוש. ההיטלה מביאה את ``file_name`` ואת ``version`` שהמיון והקיבוץ צריכים, ולא שדה כבד."""
    r, collection = _repo(heads=[{"_id": 1, "updated_at": 0, "favorited_at": 0}])
    call(r)

    pipeline = collection.pipelines[0]
    assert _stage_names(pipeline)[:5] == ["$match", "$project", "$sort", "$group", "$replaceRoot"], pipeline
    early = pipeline[1]["$project"]
    assert early.get("file_name") == 1 and early.get("version") == 1, early
    assert not any(early.get(field) for field in _HEAVY_FIELDS_EXCLUDE_PROJECTION), early
    assert pipeline[2]["$sort"] == {"file_name": 1, "version": -1}


@pytest.mark.parametrize("call", list(FOLDING.values()), ids=list(FOLDING))
def test_the_match_that_folds_keeps_the_projection_after_the_group(call):
    """``$project`` לפני המיון הראשון מבטל את ``DISTINCT_SCAN`` על ``idx_snippets_latest_version`` — נמדד —
    ולכן כאן הסדר נשאר: המיון הראשון והקיבוץ צמודים ל-``$match``, וההיטלה אחריהם."""
    r, collection = _repo(heads=[{"_id": 1, "updated_at": 0}])
    call(r)

    pipeline = collection.pipelines[0]
    assert _stage_names(pipeline)[:5] == ["$match", "$sort", "$group", "$replaceRoot", "$project"], pipeline


def test_what_the_early_projection_adds_for_the_sort_is_dropped_after_the_page():
    """``get_user_files_by_repo`` לא מבקש ``version``. הוא נכנס להיטלה בשביל המיון שבוחר את הגרסה
    האחרונה, ויורד ב-``$unset`` אחרי ה-``$limit`` — כדי שהתשובה תהיה מה שהייתה."""
    r, collection = _repo()
    r.get_user_files_by_repo(7, "repo:me/proj", 1, 50)

    pipeline = collection.pipelines[0]
    names = _stage_names(pipeline)
    assert names[-1] == "$unset" and pipeline[-1]["$unset"] == ["version"]
    assert names.index("$limit") < names.index("$unset")


@pytest.mark.parametrize(("match", "folds"), [
    ({"user_id": 7, "is_active": True}, True),
    ({"is_active": True, "user_id": 7}, True),
    ({"user_id": 7, "is_active": True, "$text": {"$search": "def"}}, False),
    ({"user_id": 7, "tags": "repo:me/proj", "is_active": True}, False),
    ({"user_id": 7, "is_favorite": True, "is_active": True}, False),
    ({"user_id": 7}, False),
    ({"user_id": {"$in": [7, 8]}, "is_active": True}, False),
], ids=["שוויון", "סדר-אחר", "text", "תגית", "מועדפים", "בלי-is_active", "אופרטור"])
def test_only_equality_on_user_and_active_folds(match, folds):
    from database.repository import _match_folds_into_distinct_scan

    assert _match_folds_into_distinct_scan(match) is folds
