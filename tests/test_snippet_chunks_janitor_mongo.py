"""ג'וב ניקוי הצ'אנקים מול **מונגו אמיתי**, בתקציב הזיכרון של Atlas Flex.

**מה קרה.** ב-7.12.2026 הג'וב נעצר בפרודקשן בשלב "מי הגרסה האחרונה" בשגיאה 292
(``QueryExceededMemoryLimitNoDiskUseAllowed``, "error while multiplanner was selecting best plan"),
ולא ניקה כלום (Sentry ‏CODEKEEPER-3S/3T). הצינור מיין לפני הקיבוץ את כל הגרסאות הפעילות, עם גוף
הקוד, ובתקרת המיון של Flex (32MB, ובלי ``allowDiskUse``) זה נפל. הצורה הנוכחית והסיבה — ב-docstring
של ``_latest_version_pipeline`` ב-``services/snippet_chunks_janitor.py``.

**למה מונגו אמיתי.** שגיאה 292 היא התנהגות של המנוע ושל המתכנן — דמה בפייתון לא יכולה לשחזר
אותה, וגם לא לומר איזו תוכנית נבחרה. הבדיקות המבניות וההתנהגותיות שלא צריכות מסד —
ב-``tests/test_snippet_chunks_janitor.py``.

**איך משחזרים את Flex** — כמו ``flex_budget`` ב-``tests/test_files_list_one_row_per_file.py``:
תקרת המיון (``internalQueryMaxBlockingSortMemoryUsageBytes``) מוקטנת ל-``SORT_BUDGET_BYTES``, והנתונים
מוקטנים איתה באותו יחס — גופי הקבצים יחד גדולים מהתקרה, והמטא-דאטה קטן ממנה בהרבה. ו-``allowDiskUse``
מכובה בצד הלקוח, כי Flex מתעלם ממנו (https://www.mongodb.com/docs/atlas/reference/flex-limitations/)
ושרת מקומי היה כותב לדיסק. האינדקסים הם של הייצור (``DatabaseManager._create_indexes``), כי הם קובעים
את התוכנית.

**מדלגים רק על "אין שרת"** (``_note_threads_harness.mongo_reachable``): כתובת שגויה או אימות שנכשל
מפילים. ב-CI של ה-PR הבדיקות האלה מדלגות, ואחרי מיזוג הן רצות (``docs/testing.rst``). הרצה מקומית::

    MONGODB_URL='mongodb://127.0.0.1:27017/test' pytest tests/test_snippet_chunks_janitor_mongo.py -v
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

pytest.importorskip("pymongo")

from bson import ObjectId  # noqa: E402
from bson.codec_options import CodecOptions, DatetimeConversion  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _mongo_sort_budget import lowered_sort_budget  # noqa: E402
from _note_threads_harness import mongo_reachable, temp_database  # noqa: E402

import services.snippet_chunks_janitor as janitor  # noqa: E402

#: תקרת מיון מוקטנת לבדיקה. מספיקה בשפע למטא-דאטה של כל המסמכים כאן, וקטנה מגופי הקבצים יחד.
SORT_BUDGET_BYTES = 1_000_000
#: גוף קובץ לכל גרסה. ``USERS × FILES × VERSIONS`` גופים הם ~2.9MB — כמעט פי שלושה מהתקרה.
BODY = "x" * 60_000
USERS = (7, 9)
FILES = 8
VERSIONS = 3
T0 = datetime(2026, 9, 1, 8, 0, tzinfo=timezone.utc)
#: גבולות של אינדקס על תאריך כוללים את התאריך המרבי של BSON — בלי ``DATETIME_AUTO`` הפענוח של
#: תשובת ה-explain זורק ``InvalidBSON`` (כמו ב-``tests/test_notes_search_threads_mongo.py``).
_EXPLAIN_CODEC = CodecOptions(datetime_conversion=DatetimeConversion.DATETIME_AUTO, tz_aware=True)


@pytest.fixture(scope="module", autouse=True)
def _mongo_server():
    """"אין שרת" נבדק פעם אחת למודול, בהקמה ולא באיסוף (``claude-md-snippets/testing.md`` §7)."""
    if not mongo_reachable():
        pytest.skip("דורש MONGODB_URL עם שרת מונגו נגיש")


@pytest.fixture
def flex_db(monkeypatch, tmp_path_factory):
    """מסד זמני עם האינדקסים של הייצור, תקרת מיון קטנה ו-``allowDiskUse`` כבוי — כמו ב-Atlas Flex.

    כל ``aggregate`` נרשם עם שם האוסף, כך שה-explain רץ על **הצינור שהג'וב שלח**. התקרה היא פרמטר של
    כל השרת, ולכן היא משתנה רק דרך ``tests/_mongo_sort_budget.lowered_sort_budget`` — נעילה משותפת
    לכל ה-workers, והערך הקודם חוזר בסיום גם כשהבדיקה נכשלה.
    """
    import pymongo.collection

    from database.manager import DatabaseManager

    with temp_database("codebot_chunks_janitor_it_") as db:
        mgr = DatabaseManager.__new__(DatabaseManager)
        mgr.db = db
        mgr.client = None
        DatabaseManager._create_indexes(mgr)

        sent: list[tuple[str, list]] = []
        original_aggregate = pymongo.collection.Collection.aggregate

        def _aggregate_without_disk(self, pipeline, *args, **kwargs):
            sent.append((self.name, list(pipeline)))
            kwargs["allowDiskUse"] = False
            return original_aggregate(self, pipeline, *args, **kwargs)

        monkeypatch.setattr(pymongo.collection.Collection, "aggregate", _aggregate_without_disk)
        monkeypatch.setattr(janitor, "_get_raw_db", lambda: db)

        with lowered_sort_budget(db.client.admin, SORT_BUDGET_BYTES, tmp_path_factory.getbasetemp().parent):
            yield db, sent


def _seed(db) -> dict[str, Any]:
    """קבצים בכמה גרסאות, לשני משתמשים עם אותם שמות, וצ'אנקים לכל גרסה.

    ובנוסף: ב-``tie.py`` שתי גרסאות עם אותו ``version`` — המאוחרת ב-``updated_at`` נוצרת **ראשונה**,
    כך שה-``_id`` שלה קטן יותר וכל שובר שוויון שאינו ``updated_at`` היה בוחר בשנייה; קובץ בסל
    המיחזור; וצ'אנקים של קובץ שכבר אינו קיים. מחזיר את המזהים שצריכים להישאר.
    """
    docs, keep = [], set()
    for user in USERS:
        for f in range(FILES):
            ids = [ObjectId() for _ in range(VERSIONS)]
            for v, oid in enumerate(ids, start=1):
                docs.append({"_id": oid, "user_id": user, "file_name": f"f{f}.py", "code": BODY,
                             "version": v, "is_active": True, "updated_at": T0 + timedelta(hours=v)})
            keep.add(ids[-1])
    newer, older = ObjectId(), ObjectId()
    docs.append({"_id": newer, "user_id": 7, "file_name": "tie.py", "code": BODY, "version": 4,
                 "is_active": True, "updated_at": T0 + timedelta(days=2)})
    docs.append({"_id": older, "user_id": 7, "file_name": "tie.py", "code": BODY, "version": 4,
                 "is_active": True, "updated_at": T0 + timedelta(days=1)})
    keep.add(newer)
    trashed = ObjectId()
    docs.append({"_id": trashed, "user_id": 9, "file_name": "trash.py", "code": BODY, "version": 1,
                 "is_active": False, "updated_at": T0})
    db.code_snippets.insert_many(docs)

    chunk_targets = [(d["user_id"], d["_id"]) for d in docs] + [(7, ObjectId())]  # האחרון — קובץ שנעלם
    db.snippet_chunks.insert_many([
        {"userId": user, "snippetId": sid, "chunkIndex": i, "codeChunk": "def f(): pass"}
        for user, sid in chunk_targets for i in range(2)
    ])
    return {"keep": keep, "chunks_before": 2 * len(chunk_targets)}


def test_the_cleanup_fits_the_flex_sort_budget_and_keeps_only_the_latest_versions(flex_db):
    """אותו מצב שהפיל את הג'וב בפרודקשן: גופי הקבצים יחד גדולים מתקרת המיון.

    על הצינור הקודם (``$sort`` ואחריו ``$first``) הריצה מחזירה ``ok=False`` עם ``latest_failed``
    (שגיאה 292) ולא מוחקת כלום. כאן — היא מסתיימת, והצ'אנקים שנשארים הם בדיוק אלה של הגרסה האחרונה
    של כל קובץ: לפי ``version``, ובשוויון לפי ``updated_at``. מה שנמחק נספר נכון.
    """
    db, _sent = flex_db
    seeded = _seed(db)

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True, report
    remaining = {d["snippetId"] for d in db.snippet_chunks.find({}, {"snippetId": 1})}
    assert remaining == seeded["keep"]
    assert report["deleted_chunks"] == seeded["chunks_before"] - db.snippet_chunks.count_documents({})
    assert report["quarantined_latest_missing"] == 0


def _values_of(node: Any, key: str) -> list:
    if isinstance(node, dict):
        return [v for k, v in node.items() if k == key] + [x for v in node.values() for x in _values_of(v, key)]
    if isinstance(node, list):
        return [x for v in node for x in _values_of(v, key)]
    return []


def test_the_latest_version_scan_reads_by_the_index_and_sorts_nothing(flex_db):
    """על **הצינורות שהג'וב שלח** ל-``code_snippets``: התוכנית שנבחרה קוראת לפי
    ``idx_snippets_latest_version`` בכל ענף של ה-``$or`` ולא סורקת את האוסף, **ואף תוכנית מועמדת אינה ממיינת** — כי
    הכשל בפרודקשן קרה בזמן שהמתכנן ניסה תוכניות ("multiplanner was selecting best plan"). והקיבוץ
    לא נשפך לדיסק."""
    db, sent = flex_db
    _seed(db)

    assert janitor.cleanup_orphan_snippet_chunks()["ok"] is True
    pipelines = [p for coll, p in sent if coll == "code_snippets"]
    # כל הזוגות נכנסים במנה אחת של ``DEFAULT_BATCH_SIZE`` — שאילתה אחת, עם ענף לכל משתמש.
    assert len(pipelines) == 1, pipelines
    assert len(pipelines[0][0]["$match"]["$or"]) == len(USERS)

    for pipeline in pipelines:
        explain = db.command(
            "explain", {"aggregate": "code_snippets", "pipeline": pipeline, "cursor": {}},
            verbosity="executionStats", codec_options=_EXPLAIN_CODEC,
        )
        stages = _values_of(explain, "stage")
        assert "COLLSCAN" not in stages, stages
        assert not any("SORT" in str(stage) for stage in stages), stages
        winning = _values_of(explain, "winningPlan")
        # כל ענף של ה-``$or`` נסרק דרך אותו אינדקס — אף ענף לא נופל לאינדקס אחר או לסריקה.
        assert set(_values_of(winning, "indexName")) == {"idx_snippets_latest_version"}, winning
        assert not any(_values_of(explain, "usedDisk")), "הקיבוץ נשפך לדיסק"


def test_the_janitor_keeps_the_version_the_worker_and_the_search_would_pick(flex_db):
    """הג'וב (``$top`` בתוך ``$group``) והצד שמאנדקס — ``is_latest_active_snippet``, ``find_one`` עם
    ``sort=`` — חייבים לבחור אותה גרסה, גם כש-``version`` או ``updated_at`` חסרים או ``None``.
    אחרת הג'וב מוחק את הצ'אנקים של הגרסה שה-worker אינדקס, או משאיר את של גרסה שהחיפוש זורק.
    ``$top`` ממיר שדה חסר ל-``null`` (תיעוד ``$top``), ו-``$sort`` ממיין חסר ו-``null`` יחד — הטסט
    הזה הוא מה שמוודא, מול השרת, שזה אותו סדר בדיוק."""
    from file_versions import SEMANTIC_LATEST_VERSION_SORT_BY

    db, _sent = flex_db
    docs = []
    shapes = [
        {"version": 2, "updated_at": T0},
        {"version": 2},                               # updated_at חסר
        {"version": 2, "updated_at": None},
        {"version": None, "updated_at": T0 + timedelta(days=9)},
        {"updated_at": T0 + timedelta(days=9)},       # version חסר
        {"version": 1, "updated_at": T0 + timedelta(days=30)},
    ]
    for f in range(len(shapes)):
        # כל קובץ מקבל סדר אחר של אותן צורות, כדי שכל זוג ייפגש פעם כשובר שוויון.
        rotated = shapes[f:] + shapes[:f]
        for shape in rotated:
            docs.append({"_id": ObjectId(), "user_id": 7, "file_name": f"m{f}.py", "is_active": True, **shape})
    db.code_snippets.insert_many(docs)
    db.snippet_chunks.insert_many([{"userId": 7, "snippetId": d["_id"]} for d in docs])

    expected = {
        db.code_snippets.find_one(
            {"user_id": 7, "file_name": f"m{f}.py", "is_active": True},
            {"_id": 1},
            sort=list(SEMANTIC_LATEST_VERSION_SORT_BY.items()),
        )["_id"]
        for f in range(len(shapes))
    }

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True, report
    assert {d["snippetId"] for d in db.snippet_chunks.find({}, {"snippetId": 1})} == expected


def test_a_run_past_its_deadline_fails_as_a_database_failure_and_deletes_nothing(flex_db):
    """הדדליין מחווט לפעולות האמיתיות של pymongo: ריצה שהדדליין שלה עבר נכשלת ב-``PyMongoError``
    (``ExecutionTimeout`` או ``ServerSelectionTimeoutError``, לפי היכן נגמר הזמן) — כלומר ``ok=False``
    עם הסיבה של השלב — ואינה מוחקת כלום. בלי הדדליין היא הייתה פשוט מסתיימת בהצלחה."""
    db, _sent = flex_db
    seeded = _seed(db)

    report = janitor.cleanup_orphan_snippet_chunks(timeout_seconds=1e-6)

    assert report["ok"] is False, report
    assert report["reason"] == "group_failed", report
    assert db.snippet_chunks.count_documents({}) == seeded["chunks_before"]
