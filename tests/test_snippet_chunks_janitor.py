"""ג'וב ניקוי הצ'אנקים היתומים.

הרקע (אישו #3332): שני מקורות של יתומים אינם עוברים דרך קוד אפליקציה בכלל.

1. **פקיעת סל המיחזור** נעשית ב-TTL index על ``deleted_expires_at``
   (``DatabaseManager._create_recycle_bin_ttl_indexes``). מונגו מוחק את
   מסמך הקובץ בצד השרת, ואף שורת קוד שלנו לא רצה.
2. **גרסאות שהוחלפו** — שמירת גרסה חדשה אינה מכבה את הקודמת, ולכן כל גרסה
   היסטורית נשארת מאונדקסת. נמדד בפרודקשן: ל-``Programming.svg`` שלושה
   מסמכי צ'אנק פעילים, אחד לכל גרסה.

הדמה כאן מממשת בפועל את השאילתות שהג'וב מריץ, ולא מחזירה תשובה קבועה —
אחרת הטסט היה עובר גם על ג'וב שאינו מסנן כלום.

מה שדמה **לא** יכולה לבדוק — שהשאילתה של הגרסה האחרונה נכנסת בתקרת המיון של
Atlas Flex (שגיאה 292, 7.12.2026) — נבדק מול מונגו אמיתי ב-
``tests/test_snippet_chunks_janitor_mongo.py``.
"""

import functools
import sys
from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId
from pymongo import ReadPreference
from pymongo.errors import OperationFailure

import services.snippet_chunks_janitor as janitor
from file_versions import SEMANTIC_LATEST_VERSION_SORT_BY

T0 = datetime(2026, 9, 1, tzinfo=timezone.utc)


class _Result:
    def __init__(self, deleted=0):
        self.deleted_count = deleted


def _chunk_filter_matches(doc, query):
    """המסנן שהג'וב שולח לצ'אנקים במחיקה ובספירה: ``userId`` ו-``snippetId $in``."""
    return doc["userId"] == query["userId"] and doc["snippetId"] in set(query["snippetId"]["$in"])


class _Chunks:
    def __init__(self, docs):
        self.docs = list(docs)
        self.deleted_filters = []
        self.counted_filters = []
        self.read_preferences = []

    def with_options(self, *, read_preference):
        self.read_preferences.append(read_preference)
        return self

    def aggregate(self, pipeline):
        assert "$group" in pipeline[0], pipeline
        groups = {}
        for doc in self.docs:
            key = (doc["userId"], doc["snippetId"])
            groups[key] = groups.get(key, 0) + 1
        return [
            {"_id": {"userId": u, "snippetId": s}, "chunks": n}
            for (u, s), n in groups.items()
        ]

    def count_documents(self, query):
        self.counted_filters.append(query)
        return sum(1 for d in self.docs if _chunk_filter_matches(d, query))

    def delete_many(self, query):
        self.deleted_filters.append(query)
        before = len(self.docs)
        self.docs = [d for d in self.docs if not _chunk_filter_matches(d, query)]
        return _Result(deleted=before - len(self.docs))


def _mongo_cmp(a, b):
    """השוואה בסגנון מונגו: ``None`` (וגם שדה חסר) ממוין לפני כל ערך אחר."""
    if a == b:
        return 0
    if a is None:
        return -1
    if b is None:
        return 1
    return -1 if a < b else 1


def _field(doc, expr):
    """ערך של ביטוי שדה (``"$name"``) על מסמך; שדה חסר הוא ``None``, כמו ש-``$top`` ממיר."""
    assert isinstance(expr, str) and expr.startswith("$"), expr
    return doc.get(expr[1:])


class _Files:
    """דמה של ``code_snippets`` שמבצעת את הצינור **כפי שהוא נכתב**, שלב אחר שלב.

    זו הנקודה: הגרסה הראשונה של הדמה מימשה מחדש בפייתון את "הגרסה האחרונה
    מנצחת" — מיון קשיח לפי ``-version`` — בלי להסתכל בכלל על הצינור שהג'וב
    שולח. אם סדר המיון בג'וב היה נשבר, הטסטים היו ממשיכים לעבור, כי הדמה
    הייתה ממילא מחזירה את התשובה הנכונה בכוחות עצמה. טסט שאינו מסוגל להיכשל
    אינו ראיה.

    כאן כל שלב נגזר מהצינור: ``$match`` מסנן, ``$project`` **באמת מסיר** את מה
    שלא נכלל — כך ששדה מיון שנשמט מההיטלה מגיע ל-``$top`` כ-``None`` והבחירה
    משתנה — ו-``$top`` בוחר לפי ה-``sortBy`` המוצהר, כולל כיוון לכל שדה. שלב
    שהדמה אינה מכירה, ``$sort`` למשל, נופל ב-``AssertionError``: הצורה הקודמת,
    עם מיון חוסם לפני הקיבוץ, היא בדיוק מה שנפל ב-Flex.
    """

    def __init__(self, docs):
        self.docs = list(docs)
        self.pipelines = []
        self.aggregate_kwargs = []
        self.read_preferences = []

    def with_options(self, *, read_preference):
        self.read_preferences.append(read_preference)
        return self

    def find(self, query, projection=None):
        wanted = set(query["_id"]["$in"])
        rest = {k: v for k, v in query.items() if k != "_id"}
        return [dict(d) for d in self.docs if d["_id"] in wanted and self._matches(d, rest)]

    def aggregate(self, pipeline, **kwargs):
        self.pipelines.append(pipeline)
        self.aggregate_kwargs.append(kwargs)
        rows = [dict(d) for d in self.docs]
        for stage in pipeline:
            assert len(stage) == 1, stage
            name, body = next(iter(stage.items()))
            if name == "$match":
                rows = [r for r in rows if self._matches(r, body)]
            elif name == "$project":
                rows = [self._project(r, body) for r in rows]
            elif name == "$group":
                rows = self._group(rows, body)
            else:
                raise AssertionError(f"stage the stub does not support: {name} in {pipeline}")
        return rows

    @classmethod
    def _matches(cls, row, match):
        for field, cond in match.items():
            if field == "$or":
                if not any(cls._matches(row, branch) for branch in cond):
                    return False
            elif isinstance(cond, dict):
                assert set(cond) == {"$in"}, cond
                if row.get(field) not in cond["$in"]:
                    return False
            elif row.get(field) != cond:
                return False
        return True

    @staticmethod
    def _project(row, spec):
        assert all(v == 1 for v in spec.values()), f"only inclusion projections are modelled: {spec}"
        return {k: v for k, v in row.items() if k == "_id" or k in spec}

    @staticmethod
    def _group(rows, group):
        key_spec = group["_id"]
        accumulators = {k: v for k, v in group.items() if k != "_id"}
        buckets = {}
        for row in rows:
            key = tuple(_field(row, expr) for expr in key_spec.values())
            buckets.setdefault(key, []).append(row)
        out = []
        for key, members in buckets.items():
            entry = {"_id": dict(zip(key_spec, key))}
            for out_name, acc in accumulators.items():
                op, args = next(iter(acc.items()))
                assert op == "$top", f"unsupported accumulator {op}"
                sort_by = args["sortBy"]

                def _cmp(a, b, sort_by=sort_by):
                    for field, direction in sort_by.items():
                        verdict = _mongo_cmp(a.get(field), b.get(field))
                        if verdict:
                            return verdict * (1 if direction >= 0 else -1)
                    return 0

                winner = sorted(members, key=functools.cmp_to_key(_cmp))[0]
                entry[out_name] = _field(winner, args["output"])
            out.append(entry)
        return out


class _DB:
    def __init__(self, chunks, files):
        self._c = {"snippet_chunks": chunks, "code_snippets": files}

    def __getitem__(self, name):
        return self._c[name]


LIVE = ObjectId()
OLD_VERSION = ObjectId()
TRASHED = ObjectId()
GONE = ObjectId()


def _build(monkeypatch, chunk_docs, file_docs, *, chunks_cls=None, files_cls=None):
    chunks = (chunks_cls or _Chunks)(chunk_docs)
    files = (files_cls or _Files)(file_docs)
    monkeypatch.setattr(janitor, "_get_raw_db", lambda: _DB(chunks, files))
    return chunks, files


@pytest.fixture()
def world(monkeypatch):
    chunk_docs = (
        [{"userId": 7, "snippetId": LIVE}] * 3
        + [{"userId": 7, "snippetId": OLD_VERSION}] * 2
        + [{"userId": 7, "snippetId": TRASHED}] * 4
        + [{"userId": 7, "snippetId": GONE}] * 5
    )
    file_docs = [
        {"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 2},
        {"_id": OLD_VERSION, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1},
        {"_id": TRASHED, "user_id": 7, "file_name": "b.py", "is_active": False, "version": 1},
        # GONE אינו קיים ב-code_snippets כלל — פקע ב-TTL של סל המיחזור.
    ]
    return _build(monkeypatch, chunk_docs, file_docs)


def test_orphans_are_deleted_and_the_live_version_survives(world):
    chunks, _files = world

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True
    assert report["orphan_snippets"] == 3  # old version + trashed + gone
    assert report["deleted_chunks"] == 2 + 4 + 5
    assert [d["snippetId"] for d in chunks.docs] == [LIVE] * 3


def test_superseded_version_is_an_orphan(world):
    """זה החלק שהגדרת "אין מסמך" הייתה מפספסת: המסמך קיים, פעיל, ופשוט
    אינו הגרסה האחרונה."""
    chunks, _files = world
    janitor.cleanup_orphan_snippet_chunks()
    assert OLD_VERSION not in {d["snippetId"] for d in chunks.docs}


def test_dry_run_reports_without_deleting(world):
    chunks, _files = world

    report = janitor.cleanup_orphan_snippet_chunks(dry_run=True)

    assert report["orphan_snippets"] == 3
    assert report["deleted_chunks"] == 0
    assert len(chunks.docs) == 14, "dry run deleted data"
    assert chunks.deleted_filters == []


def test_every_delete_is_scoped_to_a_user(world):
    """מחיקה חוצת-משתמשים היא בדיוק סוג התקלה שאסור לג'וב תחזוקה."""
    chunks, _files = world
    janitor.cleanup_orphan_snippet_chunks()

    assert chunks.deleted_filters
    for query in chunks.deleted_filters + chunks.counted_filters:
        assert "userId" in query and "snippetId" in query


def test_non_objectid_snippet_ids_are_reported_not_deleted(monkeypatch):
    """מזהה מסוג אחר לא יימצא ב-``$lookup`` ולכן ייראה יתום.

    זה בדיוק הכשל השקט שאסור לנו — מדווחים ולא מוחקים.
    """
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": "legacy-string-id"}] * 3,
        [],
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["skipped_non_objectid"] == 1
    assert report["deleted_chunks"] == 0
    assert len(chunks.docs) == 3


def test_no_database_is_reported_as_not_ok(monkeypatch):
    """``ok=False`` אינו "אין מה לנקות" — הוא "לא הצלחתי לבדוק".

    ה-job runner ב-main.py מסתמך על זה כדי לא לרשום ריצה כושלת כהצלחה.
    """
    monkeypatch.setattr(janitor, "_get_raw_db", lambda: None)

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is False
    assert report["reason"] == "no_db"


def test_empty_collection_is_ok(monkeypatch):
    _build(monkeypatch, [], [])
    report = janitor.cleanup_orphan_snippet_chunks()
    assert report["ok"] is True and report["orphan_snippets"] == 0


# --- מבנה הצינור של הגרסה האחרונה -----------------------------------------


def _stages(pipeline):
    return [next(iter(stage)) for stage in pipeline]


def test_latest_version_pipeline_is_match_project_top_with_no_blocking_sort(world):
    """הצורה שנכנסת בתקרת המיון של Flex: ``$match``, היטלת הכללה **צמודה** אליו, ו-``$group``
    עם ``$top`` — בלי ``$sort``.

    על הצורה הקודמת (``$sort`` ואחריו ``$first``) הטסט נופל: זה המיון החוסם על המסמכים
    המלאים שנפל ב-7.12.2026 בשגיאה 292. הכלל "הגרסה האחרונה מנצחת" חייב להיות בצינור,
    לא בקוד הפייתון שסביבו — בלי ה-``sortBy`` היורד מונגו היה מחזיר גרסה שרירותית,
    והג'וב היה מוחק את הצ'אנקים של הגרסה החיה.
    """
    _chunks, files = world
    janitor.cleanup_orphan_snippet_chunks()

    assert files.pipelines, "the janitor never asked which version is the latest"
    for pipeline in files.pipelines:
        assert _stages(pipeline) == ["$match", "$project", "$group"], pipeline
        match, project, group = (next(iter(s.values())) for s in pipeline)

        # ``$or`` בשורש, ענף לכל משתמש: ``user_id`` ו-``is_active`` בשוויון — התחילית של
        # ``idx_snippets_latest_version`` בכל ענף — ו-``$in`` על השמות של המשתמש הזה בלבד.
        assert set(match) == {"$or"}, match
        for branch in match["$or"]:
            assert set(branch) == {"user_id", "is_active", "file_name"}, branch
            assert not isinstance(branch["user_id"], dict), "user_id is an equality in every branch"
            assert branch["is_active"] is True
            assert set(branch["file_name"]) == {"$in"}

        # הכללה של שדות המפתח ושדות המיון בלבד — גוף הקוד אינו מגיע לקיבוץ.
        assert project == {"user_id": 1, "file_name": 1, "version": 1, "updated_at": 1}, project

        assert group["_id"] == {"user_id": "$user_id", "file_name": "$file_name"}
        assert set(group) == {"_id", "latest"}
        top = group["latest"]["$top"]
        assert top["output"] == "$_id"
        # הסדר עצמו, כולל סדר המפתחות: גרסה, ואז תאריך עדכון, ואז ``_id``.
        assert list(top["sortBy"].items()) == [("version", -1), ("updated_at", -1), ("_id", -1)]
        assert top["sortBy"] == SEMANTIC_LATEST_VERSION_SORT_BY


def test_each_user_gets_its_own_branch_and_a_shared_file_name_does_not_mix(monkeypatch):
    """ענף לכל משתמש, באותה שאילתה. ל-7 ול-9 יש ``a.py``, ולגרסה של 9 מספר גבוה יותר; הגרסה
    החיה של 7 נשארת, והישנה שלו נמחקת."""
    mine_new, mine_old, theirs = ObjectId(), ObjectId(), ObjectId()
    chunks, files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": mine_new}, {"userId": 7, "snippetId": mine_old},
         {"userId": 9, "snippetId": theirs}],
        [
            {"_id": mine_new, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 2},
            {"_id": mine_old, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1},
            {"_id": theirs, "user_id": 9, "file_name": "a.py", "is_active": True, "version": 5},
        ],
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True
    [pipeline] = files.pipelines
    branches = pipeline[0]["$match"]["$or"]
    assert sorted((b["user_id"], tuple(b["file_name"]["$in"])) for b in branches) == [(7, ("a.py",)), (9, ("a.py",))]
    assert {d["snippetId"] for d in chunks.docs} == {mine_new, theirs}


def test_the_number_of_queries_follows_the_pairs_not_the_users(monkeypatch):
    """מנה של ``batch_size`` **זוגות**: שלושה משתמשים, חמישה קבצים, מנות של שניים — שלוש שאילתות,
    ולא שאילתה לכל משתמש. משתמש שהשמות שלו נחצים בין מנות מופיע בשתיהן, כל פעם עם השמות שלו בלבד,
    והתוצאה זהה לריצה במנה אחת."""
    files_docs, chunk_docs, live = [], [], set()
    for user, names in ((7, ("a.py", "b.py", "c.py")), (8, ("a.py",)), (9, ("z.py",))):
        for name in names:
            new, old = ObjectId(), ObjectId()
            files_docs += [
                {"_id": new, "user_id": user, "file_name": name, "is_active": True, "version": 2},
                {"_id": old, "user_id": user, "file_name": name, "is_active": True, "version": 1},
            ]
            chunk_docs += [{"userId": user, "snippetId": new}, {"userId": user, "snippetId": old}]
            live.add(new)
    chunks, files = _build(monkeypatch, chunk_docs, files_docs)

    report = janitor.cleanup_orphan_snippet_chunks(batch_size=2)

    assert report["ok"] is True
    assert len(files.pipelines) == 3  # ceil(5 / 2)
    owner = {(d["user_id"], d["file_name"]) for d in files_docs}
    for pipeline in files.pipelines:
        names_in_batch = 0
        for branch in pipeline[0]["$match"]["$or"]:
            for name in branch["file_name"]["$in"]:
                assert (branch["user_id"], name) in owner, "a name was sent under the wrong user"
                names_in_batch += 1
        assert names_in_batch <= 2
    assert {d["snippetId"] for d in chunks.docs} == live


def test_a_version_tie_is_broken_by_updated_at_and_then_by_id(monkeypatch):
    """שתי גרסאות פעילות עם אותו ``version``: המאוחרת ב-``updated_at`` מנצחת, גם כשה-``_id``
    שלה **קטן** יותר. ובשוויון גם בתאריך — ה-``_id`` הגבוה.

    הסדר נבחר כך שכל קיצור נופל: היטלה שמשמיטה את ``updated_at``, או ``sortBy`` בלעדיו,
    היו משאירים את ה-``_id`` להכריע — ומוחקים את הגרסה החיה של ``a.py``.
    """
    newer = ObjectId()  # נוצר ראשון, ולכן ה-``_id`` שלו הקטן מבין השניים
    older = ObjectId()
    tie_low, tie_high = ObjectId(), ObjectId()
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": s} for s in (newer, older, tie_low, tie_high)],
        [
            {"_id": newer, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 3,
             "updated_at": T0 + timedelta(days=2)},
            {"_id": older, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 3,
             "updated_at": T0 + timedelta(days=1)},
            {"_id": tie_low, "user_id": 7, "file_name": "b.py", "is_active": True, "version": 1,
             "updated_at": T0},
            {"_id": tie_high, "user_id": 7, "file_name": "b.py", "is_active": True, "version": 1,
             "updated_at": T0},
        ],
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True
    assert {d["snippetId"] for d in chunks.docs} == {newer, tie_high}


# --- בעלות חוצת-משתמשים (K12) --------------------------------------------


def test_chunk_pointing_at_another_users_snippet_is_deleted(monkeypatch):
    """הפילטר של ``$vectorSearch`` הוא על ``userId`` של הצ'אנק.

    צ'אנק של משתמש 7 שמצביע על קובץ של משתמש 9 היה צף בתוצאות של 7 עם תוכן
    של 9. השארתו היא הסיכון, לא מחיקתו.
    """
    foreign = ObjectId()
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": foreign}] * 4,
        [{"_id": foreign, "user_id": 9, "file_name": "secret.py",
          "is_active": True, "version": 1}],
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ownership_mismatch"] == 1
    assert report["deleted_chunks"] == 4
    assert chunks.docs == []


def test_active_snippet_without_a_file_name_is_quarantined_not_deleted(monkeypatch):
    """רשומה פגומה: פעילה, אבל בלי שם קובץ.

    היא אינה נכנסת לשלב "הגרסה האחרונה", ולכן ``latest`` לעולם לא יכיל אותה.
    היעדר המפתח **אינו** ראיה שהצ'אנקים יתומים — במקרה מפוקפק לא מוחקים.
    """
    broken = ObjectId()
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": broken}] * 6,
        [{"_id": broken, "user_id": 7, "file_name": "", "is_active": True, "version": 1}],
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["quarantined_no_file_name"] == 1
    assert report["orphan_snippets"] == 0
    assert report["deleted_chunks"] == 0
    assert len(chunks.docs) == 6


# --- ההגנות של מחיקה לפי מקור (one-way-sync-orphans) ----------------------


class _FilesThatMissAName(_Files):
    """השאילתה של הגרסה האחרונה אינה מחזירה את ``b.py`` — כמו קובץ שנזרק לסל בין השלבים,
    או קריאה שלא תיארה אותו."""

    def aggregate(self, pipeline, **kwargs):
        return [r for r in super().aggregate(pipeline, **kwargs) if r["_id"]["file_name"] != "b.py"]


def test_an_active_snippet_missing_from_the_latest_scan_is_kept_and_counted(monkeypatch):
    """היעדר מהתשובה אינו ראיה שהצ'אנקים יתומים. בלי ההגנה, ``latest.get(key)`` היה ``None``,
    והצ'אנקים של ``b.py`` — קובץ פעיל — היו נמחקים. היתומים האחרים באותה ריצה עדיין נמחקים."""
    live_b = ObjectId()
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": live_b}] * 2
        + [{"userId": 7, "snippetId": LIVE}, {"userId": 7, "snippetId": OLD_VERSION}],
        [
            {"_id": live_b, "user_id": 7, "file_name": "b.py", "is_active": True, "version": 1},
            {"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 2},
            {"_id": OLD_VERSION, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1},
        ],
        files_cls=_FilesThatMissAName,
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True
    assert report["quarantined_latest_missing"] == 1
    assert report["orphan_snippets"] == 1
    assert [d["snippetId"] for d in chunks.docs].count(live_b) == 2
    assert OLD_VERSION not in {d["snippetId"] for d in chunks.docs}


def test_every_read_is_from_the_primary(world):
    """הקריאה שמחליטה על מחיקה מגיעה מה-primary, במפורש — לא ממה שהלקוח קיבל מכתובת החיבור.
    משני שמפגר אינו מכיר גרסה שנשמרה זה עתה."""
    chunks, files = world
    janitor.cleanup_orphan_snippet_chunks()
    assert files.read_preferences == [ReadPreference.PRIMARY]
    assert chunks.read_preferences == [ReadPreference.PRIMARY]


class _FilesWithoutOptions:
    """אוסף שאין לו ``with_options`` — באג או דמה חסרה, לא תקלת מסד."""

    def __init__(self, docs):
        self.docs = list(docs)


def test_a_collection_without_read_options_raises_and_deletes_nothing(monkeypatch):
    """R10: חוסר כזה אינו "המסד לא ענה". הוא עולה, לפני כל מחיקה, ולא הופך בשקט לקריאה בלי
    ההגנה."""
    chunks, _files = _build(
        monkeypatch, [{"userId": 7, "snippetId": GONE}] * 3, [], files_cls=_FilesWithoutOptions
    )
    with pytest.raises(AttributeError):
        janitor.cleanup_orphan_snippet_chunks()
    assert len(chunks.docs) == 3 and chunks.deleted_filters == []


def test_chunks_whose_snippets_are_all_unknown_delete_nothing(monkeypatch):
    """בדיקת החפיפה: יש צ'אנקים ואף אחד מהקבצים שלהם לא נמצא — קריאה שכנראה הגיעה למסד או
    לאוסף אחר. לא "הכול יתום": לא מוחקים כלום, והריצה נכשלת.

    והעוגן החיובי, באותו טסט: ברגע שקובץ אחד כן נמצא, אותו צ'אנק יתום נמחק."""
    chunks, files = _build(monkeypatch, [{"userId": 7, "snippetId": GONE}] * 5, [])

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is False
    assert report["reason"] == "no_overlap"
    assert report["deleted_chunks"] == 0
    assert len(chunks.docs) == 5 and chunks.deleted_filters == []

    files.docs.append({"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1})
    chunks.docs.append({"userId": 7, "snippetId": LIVE})

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True
    assert [d["snippetId"] for d in chunks.docs] == [LIVE]


class _ChunksThatClaimToDelete(_Chunks):
    """המחיקה מדווחת שמחקה, ובפועל לא מחקה כלום."""

    def delete_many(self, query):
        self.deleted_filters.append(query)
        return _Result(deleted=sum(1 for d in self.docs if _chunk_filter_matches(d, query)))


def test_deletions_are_counted_from_a_read_back_not_from_what_the_delete_returned(monkeypatch):
    """K11: ``deleted_count`` הוא דיווח, לא מצב. מחיקה שמדווחת 5 ולא מחקה נספרת 0, והריצה
    נכשלת עם מה שנשאר."""
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": GONE}] * 5 + [{"userId": 7, "snippetId": LIVE}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1}],
        chunks_cls=_ChunksThatClaimToDelete,
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is False
    assert report["reason"] == "delete_failed"
    assert report["deleted_chunks"] == 0
    assert report["undeleted_chunks"] == 5
    assert report["delete_failed_batches"] == 1


class _ChunksThatReportNothing(_Chunks):
    """המחיקה מוחקת, ומחזירה ``deleted_count`` של 0."""

    def delete_many(self, query):
        super().delete_many(query)
        return _Result(deleted=0)


def test_a_delete_that_reports_zero_is_still_counted_by_what_is_gone(monkeypatch):
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": GONE}] * 5 + [{"userId": 7, "snippetId": LIVE}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1}],
        chunks_cls=_ChunksThatReportNothing,
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True
    assert report["deleted_chunks"] == 5
    assert [d["snippetId"] for d in chunks.docs] == [LIVE]


class _ChunksFailingOnce(_Chunks):
    """המחיקה הראשונה נכשלת בכשל מסד; כל השאר עוברות."""

    def __init__(self, docs):
        super().__init__(docs)
        self.failed = False

    def delete_many(self, query):
        if not self.failed:
            self.failed = True
            self.deleted_filters.append(query)
            raise OperationFailure("simulated delete failure")
        return super().delete_many(query)


def test_a_failed_batch_is_counted_and_the_other_batches_still_run(monkeypatch):
    """כשל מסד באצווה אחת אינו עוצר את שאר האצוות — לא של אותו משתמש ולא של אחר — והריצה
    מסומנת כשל. אצווה של מזהה אחד, כדי שלמשתמש 7 יהיו שתי אצוות והראשונה תיפול."""
    gone_a, gone_b, live9, gone9 = ObjectId(), ObjectId(), ObjectId(), ObjectId()
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": gone_a}, {"userId": 7, "snippetId": gone_b},
         {"userId": 7, "snippetId": LIVE},
         {"userId": 9, "snippetId": gone9}, {"userId": 9, "snippetId": live9}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1},
         {"_id": live9, "user_id": 9, "file_name": "a.py", "is_active": True, "version": 1}],
        chunks_cls=_ChunksFailingOnce,
    )

    report = janitor.cleanup_orphan_snippet_chunks(batch_size=1)

    assert report["ok"] is False
    assert report["reason"] == "delete_failed"
    assert report["delete_failed_batches"] == 1
    assert report["deleted_chunks"] == 2
    [failed_query] = chunks.deleted_filters[:1]
    survivor = failed_query["snippetId"]["$in"][0]
    assert {d["snippetId"] for d in chunks.docs} == {survivor, LIVE, live9}


class _ChunksWithABug(_Chunks):
    def delete_many(self, query):
        raise RuntimeError("a bug, not a database failure")


def test_a_bug_in_the_delete_path_is_raised_not_counted_as_a_database_failure(monkeypatch):
    """R10: ``delete_failed`` הוצהר לכשל של המסד (``PyMongoError``). חריגה אחרת היא באג, והיא
    עולה — ``main.py`` רושם אותה עם traceback, במקום תווית של "המחיקה נכשלה"."""
    _build(
        monkeypatch,
        [{"userId": 7, "snippetId": GONE}, {"userId": 7, "snippetId": LIVE}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1}],
        chunks_cls=_ChunksWithABug,
    )
    with pytest.raises(RuntimeError, match="a bug"):
        janitor.cleanup_orphan_snippet_chunks()


# --- בדיקה חוזרת לפני המחיקה, וספירה כשהמחיקה נכשלה באמצע -----------------


class _FilesRestoredDuringTheRun(_Files):
    """``b.py`` (``TRASHED``) משוחזר מהסל אחרי שהג'וב כבר סיווג אותו — כאן, מיד אחרי שלב 3."""

    def aggregate(self, pipeline, **kwargs):
        rows = super().aggregate(pipeline, **kwargs)
        for doc in self.docs:
            if doc["_id"] == TRASHED:
                doc["is_active"] = True
        return rows


def test_a_file_restored_after_the_scan_keeps_its_chunks(monkeypatch):
    """הסיווג נעשה על תמונה מתחילת הריצה. קובץ שהיה בסל ושוחזר מאז מסומן לאינדוקס מחדש, וה-worker
    כותב לו צ'אנקים — ובלי הבדיקה החוזרת המחיקה הייתה מוחקת אותם, והקובץ היה נשאר בלי צ'אנקים
    עד השמירה הבאה. גרסה שהוחלפה (``OLD_VERSION``, פעילה) עדיין נמחקת: היא אינה "חוזרת"."""
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": LIVE}] * 3 + [{"userId": 7, "snippetId": OLD_VERSION}] * 2
        + [{"userId": 7, "snippetId": TRASHED}] * 4 + [{"userId": 7, "snippetId": GONE}] * 5,
        [
            {"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 2},
            {"_id": OLD_VERSION, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1},
            {"_id": TRASHED, "user_id": 7, "file_name": "b.py", "is_active": False, "version": 1},
        ],
        files_cls=_FilesRestoredDuringTheRun,
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True
    assert report["kept_reactivated"] == 1
    assert report["deleted_chunks"] == 2 + 5
    assert sorted(str(d["snippetId"]) for d in chunks.docs) == sorted([str(LIVE)] * 3 + [str(TRASHED)] * 4)


class _FilesRestoringAForeignSnippet(_Files):
    """סניפט של משתמש 9, שבסל בזמן הסיווג, משוחזר מיד אחרי שלב 3."""

    def __init__(self, docs, restored_id):
        super().__init__(docs)
        self.restored_id = restored_id

    def aggregate(self, pipeline, **kwargs):
        rows = super().aggregate(pipeline, **kwargs)
        for doc in self.docs:
            if doc["_id"] == self.restored_id:
                doc["is_active"] = True
        return rows


def test_a_restored_snippet_of_another_user_does_not_save_a_mismatched_chunk(monkeypatch):
    """צ'אנק של 7 שמצביע על סניפט של 9 נמחק גם כשהסניפט פעיל (K12). שחזור של הסניפט בזמן הריצה אינו
    מכשיר אותו: הבדיקה החוזרת שואלת "פעיל **ושייך למשתמש של הצ'אנקים**", ולא רק "פעיל"."""
    foreign = ObjectId()
    docs = [
        {"_id": foreign, "user_id": 9, "file_name": "secret.py", "is_active": False, "version": 1},
        {"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1},
    ]
    chunks = _Chunks([{"userId": 7, "snippetId": foreign}] * 3 + [{"userId": 7, "snippetId": LIVE}])
    files = _FilesRestoringAForeignSnippet(docs, foreign)
    monkeypatch.setattr(janitor, "_get_raw_db", lambda: _DB(chunks, files))

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True
    assert report["kept_reactivated"] == 0
    assert [d["snippetId"] for d in chunks.docs] == [LIVE]


class _FilesFirstRecheckFails(_Files):
    """הבדיקה החוזרת הראשונה נכשלת בכשל מסד; הבאות עוברות."""

    def __init__(self, docs):
        super().__init__(docs)
        self.rechecks = 0

    def find(self, query, projection=None):
        if "is_active" in query:
            self.rechecks += 1
            if self.rechecks == 1:
                raise OperationFailure("simulated re-check failure")
        return super().find(query, projection)


def test_a_failed_recheck_deletes_nothing_from_that_batch_and_the_next_batch_still_runs(monkeypatch):
    """בלי תשובה לשאלה "האם שוחזר?" לא מוחקים — לא מניחים "לא". ואצווה כזו לא עוצרת את הבאה:
    מנות של מזהה אחד, הבדיקה של הראשונה נכשלת, והשנייה נמחקת."""
    gone_a, gone_b = ObjectId(), ObjectId()
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": gone_a}] * 2 + [{"userId": 7, "snippetId": gone_b}] * 3
        + [{"userId": 7, "snippetId": LIVE}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1}],
        files_cls=_FilesFirstRecheckFails,
    )

    report = janitor.cleanup_orphan_snippet_chunks(batch_size=1)

    assert report["ok"] is False and report["reason"] == "delete_failed"
    assert report["delete_failed_batches"] == 1
    remaining = [d["snippetId"] for d in chunks.docs]
    assert remaining.count(LIVE) == 1
    # בדיוק אחד משני היתומים נשאר — זה שהבדיקה שלו נכשלה — והשני נמחק במלואו.
    assert sorted((remaining.count(gone_a), remaining.count(gone_b))) in ([0, 2], [0, 3])
    assert report["deleted_chunks"] in (2, 3) and report["deleted_chunks"] + len(remaining) - 1 == 5


class _ChunksDeleteRaisesAfterDeletingTheFirstId(_Chunks):
    """המחיקה מספיקה למחוק את המזהה הראשון באצווה, ואז זורקת."""

    def delete_many(self, query):
        first = query["snippetId"]["$in"][0]
        super().delete_many({"userId": query["userId"], "snippetId": {"$in": [first]}})
        raise OperationFailure("simulated failure after a partial delete")


def test_a_delete_that_fails_midway_is_still_counted_by_what_is_gone(monkeypatch):
    """המחיקה זרקה אחרי שמחקה חלק. בלי הספירה החוזרת במסלול הכשל, ``deleted_chunks`` היה 0 והחלק
    שנמחק היה נעלם מהסיכום."""
    gone_a, gone_b = ObjectId(), ObjectId()
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": gone_a}] * 2 + [{"userId": 7, "snippetId": gone_b}] * 3
        + [{"userId": 7, "snippetId": LIVE}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1}],
        chunks_cls=_ChunksDeleteRaisesAfterDeletingTheFirstId,
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is False and report["reason"] == "delete_failed"
    assert report["deleted_chunks"] == 2
    assert report["undeleted_chunks"] == 3
    assert report["delete_failed_batches"] == 1


class _ChunksDeleteRaisesAfterDeletingEverything(_Chunks):
    def delete_many(self, query):
        super().delete_many(query)
        raise OperationFailure("simulated failure after the delete took effect")


def test_a_delete_that_raises_but_took_effect_counts_as_done(monkeypatch):
    """המצב קובע ולא הדיווח (K11): המחיקה זרקה, אבל הספירה מראה שהאצווה ריקה — היא הושלמה."""
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": GONE}] * 5 + [{"userId": 7, "snippetId": LIVE}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1}],
        chunks_cls=_ChunksDeleteRaisesAfterDeletingEverything,
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True
    assert report["deleted_chunks"] == 5
    assert report["delete_failed_batches"] == 0


class _ChunksRecountFails(_Chunks):
    """הספירה **שאחרי** המחיקה נכשלת; זו שלפניה עוברת."""

    def __init__(self, docs):
        super().__init__(docs)
        self.counts = 0

    def count_documents(self, query):
        self.counts += 1
        if self.counts % 2 == 0:
            raise OperationFailure("simulated recount failure")
        return super().count_documents(query)


def test_a_batch_whose_recount_failed_is_reported_as_uncounted(monkeypatch):
    """אי אפשר לדעת כמה נמחק — לא מנחשים: האצווה נכשלת ונספרת ב-``uncounted_batches``."""
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": GONE}] * 5 + [{"userId": 7, "snippetId": LIVE}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1}],
        chunks_cls=_ChunksRecountFails,
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is False and report["reason"] == "delete_failed"
    assert report["uncounted_batches"] == 1 and report["delete_failed_batches"] == 1
    assert report["deleted_chunks"] == 0


# --- מסד no-op ודדליין ----------------------------------------------------


class _RealDatabaseNamedNoopDb(_DB):
    name = "noop_db"


def test_a_real_database_that_happens_to_be_named_noop_db_is_cleaned(world, monkeypatch):
    """הזיהוי של מסד ה-no-op הוא לפי טיפוס (``services.db_provider.is_noop_db``), ולא לפי השם —
    ``"noop_db"`` הוא גם שם חוקי למסד אמיתי, וניקוי שלו לא אמור להיעצר כ-``no_db``."""
    chunks, files = world
    monkeypatch.setattr(janitor, "_get_raw_db", lambda: _RealDatabaseNamedNoopDb(chunks, files))

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is True and report["orphan_snippets"] == 3


def test_the_noop_database_is_reported_as_no_db(monkeypatch):
    """``services.db_provider.get_db`` מחזיר ``_NoOpDB`` כשהחיבור נכשל בעלייה. זו תקלת מסד, לא באג:
    ``reason: no_db``, ולא ``AttributeError`` על ``with_options`` של האוסף המדומה."""
    from services.db_provider import _NoOpDB

    monkeypatch.setattr(janitor, "_get_raw_db", lambda: _NoOpDB())

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is False and report["reason"] == "no_db"


class _Deadline:
    def __init__(self):
        self.seconds = []
        self.active = False

    def __call__(self, seconds):
        self.seconds.append(seconds)
        return self

    def __enter__(self):
        self.active = True

    def __exit__(self, *exc):
        self.active = False
        return False


def test_every_database_call_runs_inside_one_deadline(monkeypatch):
    """בלי דדליין, שאילתה שהשרת קיבל ולא סיים תולה את החוט לנצח, וההרצה נשארת ב-``RUNNING`` —
    ו-``JobTracker`` דוחה כל הרצה הבאה של הג'וב. כל קריאה למסד חייבת לרוץ בתוך ה-``pymongo.timeout``
    של הריצה, בערך של ``RUN_TIMEOUT_SECONDS`` או של ``timeout_seconds``."""
    deadline = _Deadline()
    monkeypatch.setattr(janitor, "_db_timeout", deadline)
    calls_outside = []

    class _GuardedChunks(_Chunks):
        def aggregate(self, pipeline):
            calls_outside.append(not deadline.active)
            return super().aggregate(pipeline)

        def count_documents(self, query):
            calls_outside.append(not deadline.active)
            return super().count_documents(query)

        def delete_many(self, query):
            calls_outside.append(not deadline.active)
            return super().delete_many(query)

    class _GuardedFiles(_Files):
        def aggregate(self, pipeline, **kwargs):
            calls_outside.append(not deadline.active)
            return super().aggregate(pipeline, **kwargs)

        def find(self, query, projection=None):
            calls_outside.append(not deadline.active)
            return super().find(query, projection)

    _build(
        monkeypatch,
        [{"userId": 7, "snippetId": GONE}] * 2 + [{"userId": 7, "snippetId": LIVE}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1}],
        chunks_cls=_GuardedChunks,
        files_cls=_GuardedFiles,
    )

    assert janitor.cleanup_orphan_snippet_chunks()["ok"] is True
    assert janitor.cleanup_orphan_snippet_chunks(timeout_seconds=12)["ok"] is True

    assert deadline.seconds == [janitor.RUN_TIMEOUT_SECONDS, 12]
    assert calls_outside and not any(calls_outside), calls_outside


# --- שורת הסיכום ---------------------------------------------------------


def test_the_summary_line_carries_what_was_deleted_and_every_nonzero_diagnostic():
    ok = {"ok": True, "deleted_chunks": 4, "orphan_snippets": 2, "chunk_groups": 9,
          "quarantined_latest_missing": 0, "delete_failed_batches": 0}
    assert janitor.describe_summary(ok) == "Deleted 4 chunks from 2 orphan snippets (9 groups scanned)"

    failed = {"ok": False, "reason": "delete_failed", "deleted_chunks": 7, "orphan_snippets": 3,
              "chunk_groups": 10, "delete_failed_batches": 1, "undeleted_chunks": 2,
              "uncounted_batches": 0, "kept_reactivated": 1}
    assert janitor.describe_summary(failed) == (
        "Deleted 7 chunks from 3 orphan snippets (10 groups scanned); "
        "kept_reactivated=1, delete_failed_batches=1, undeleted_chunks=2, reason=delete_failed"
    )


# --- כשל בשלבי הקיבוץ והשליפה --------------------------------------------


class _ChunksGroupFails(_Chunks):
    def __init__(self, docs, exc):
        super().__init__(docs)
        self.exc = exc

    def aggregate(self, pipeline):
        raise self.exc


class _FilesLookupFails(_Files):
    def __init__(self, docs, exc):
        super().__init__(docs)
        self.exc = exc

    def find(self, query, projection=None):
        raise self.exc


def test_a_database_failure_while_grouping_the_chunks_stops_before_deleting(monkeypatch):
    chunks = _ChunksGroupFails([{"userId": 7, "snippetId": GONE}], OperationFailure("simulated group failure"))
    monkeypatch.setattr(janitor, "_get_raw_db", lambda: _DB(chunks, _Files([])))

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is False and report["reason"] == "group_failed"
    assert chunks.deleted_filters == []


def test_a_database_failure_while_looking_up_the_snippets_stops_before_deleting(monkeypatch):
    chunks = _Chunks([{"userId": 7, "snippetId": GONE}])
    files = _FilesLookupFails([], OperationFailure("simulated lookup failure"))
    monkeypatch.setattr(janitor, "_get_raw_db", lambda: _DB(chunks, files))

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is False and report["reason"] == "lookup_failed"
    assert chunks.deleted_filters == []


def test_a_bug_while_grouping_or_looking_up_is_raised_not_labelled_a_database_failure(monkeypatch):
    """R10: ``group_failed`` ו-``lookup_failed`` הוצהרו לכשל מסד. באג עולה, עם traceback."""
    chunks = _ChunksGroupFails([{"userId": 7, "snippetId": GONE}], KeyError("a bug while grouping"))
    monkeypatch.setattr(janitor, "_get_raw_db", lambda: _DB(chunks, _Files([])))
    with pytest.raises(KeyError):
        janitor.cleanup_orphan_snippet_chunks()

    chunks = _Chunks([{"userId": 7, "snippetId": GONE}])
    files = _FilesLookupFails([], KeyError("a bug while looking up"))
    monkeypatch.setattr(janitor, "_get_raw_db", lambda: _DB(chunks, files))
    with pytest.raises(KeyError):
        janitor.cleanup_orphan_snippet_chunks()
    assert chunks.deleted_filters == []


# --- כשל בשלב הגרסה האחרונה -----------------------------------------------


class _FilesOverTheSortLimit(_Files):
    def aggregate(self, pipeline, **kwargs):
        raise OperationFailure(
            "Sort exceeded memory limit of 33554432 bytes", code=292,
        )


def test_a_database_failure_in_the_latest_scan_stops_before_deleting(monkeypatch):
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": GONE}, {"userId": 7, "snippetId": LIVE}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1}],
        files_cls=_FilesOverTheSortLimit,
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["ok"] is False
    assert report["reason"] == "latest_failed"
    assert len(chunks.docs) == 2 and chunks.deleted_filters == []


class _FilesWithABug(_Files):
    def aggregate(self, pipeline, **kwargs):
        raise KeyError("a bug in the scan")


def test_a_bug_in_the_latest_scan_is_raised_not_labelled_latest_failed(monkeypatch):
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": GONE}, {"userId": 7, "snippetId": LIVE}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1}],
        files_cls=_FilesWithABug,
    )
    with pytest.raises(KeyError):
        janitor.cleanup_orphan_snippet_chunks()
    assert len(chunks.docs) == 2


# --- ריצה בלי bson --------------------------------------------------------


def test_missing_bson_fails_closed(monkeypatch):
    """בלי ``bson`` אי אפשר לדעת אם מזהה הוא ``ObjectId``.

    fail-closed: לא מוחקים. ההיפך — להניח "כן ObjectId" — היה מכניס מזהים
    לא ידועים למסלול המחיקה בדיוק כשהיכולת לבדוק אותם אבדה.
    """
    # ``_is_object_id`` מייבא את ``bson`` בתוך הפונקציה, ולכן מדמים כאן את
    # ה-``ImportError`` עצמו: ``None`` ב-``sys.modules`` גורם ל-import להיכשל.
    monkeypatch.setitem(sys.modules, "bson", None)

    chunks, _files = _build(monkeypatch, [{"userId": 7, "snippetId": GONE}] * 3, [])
    report = janitor.cleanup_orphan_snippet_chunks()

    assert report["skipped_non_objectid"] == 1
    assert report["deleted_chunks"] == 0
    assert len(chunks.docs) == 3


# --- allowDiskUse ---------------------------------------------------------


class _ChunksWithDiskUse(_Chunks):
    """דמה שמקבלת ``allowDiskUse`` — כמו pymongo אמיתי."""

    def __init__(self, docs):
        super().__init__(docs)
        self.aggregate_kwargs = []

    def aggregate(self, pipeline, **kwargs):
        self.aggregate_kwargs.append(kwargs)
        return super().aggregate(pipeline)


def test_group_stage_is_allowed_to_spill_to_disk(monkeypatch):
    """``$group`` מוגבל ל-100MB בזיכרון, והוא רץ **לפני** כל ה-batching.

    בלי ``allowDiskUse`` הג'וב היה מפסיק לנקות בדיוק כשהקולקציה גדלה מספיק
    כדי שיהיה מה לנקות בה.
    """
    chunks, _files = _build(
        monkeypatch,
        [{"userId": 7, "snippetId": GONE}] * 2 + [{"userId": 7, "snippetId": LIVE}],
        [{"_id": LIVE, "user_id": 7, "file_name": "a.py", "is_active": True, "version": 1}],
        chunks_cls=_ChunksWithDiskUse,
    )

    report = janitor.cleanup_orphan_snippet_chunks()

    assert chunks.aggregate_kwargs == [{"allowDiskUse": True}]
    assert report["ok"] is True


def test_falls_back_when_the_driver_rejects_allow_disk_use(world):
    """דמות ומנהלים ישנים לא מקבלים את הפרמטר; ``TypeError`` אינו כשל אמיתי."""
    chunks, _files = world
    report = janitor.cleanup_orphan_snippet_chunks()
    assert report["ok"] is True and report["orphan_snippets"] == 3
