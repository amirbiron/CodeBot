#!/usr/bin/env python3
"""כמה בתים מחזיקים המיונים בצינור "הגרסה האחרונה לכל קובץ" — לפני ההקדמה של ההיטלה ואחריה.

``_latest_per_file_page`` ב-``database/repository.py`` שם את ההיטלה צמודה ל-``$match`` כשה-``match`` אינו
מתקפל ל-``DISTINCT_SCAN`` (מסלול 2 ב-docstring שלו). הסקריפט מריץ את הקוראים דרך ``Repository``, מקליט
את הצינור שהם שלחו, ומודד שתי צורות שלו על אותם נתונים:

- **"נשלח"** — הצינור שהקוד שולח היום.
- **"קודם"** — אותו צינור כשההיטלה מוחזרת אל אחרי ה-``$replaceRoot``, כמו שהיה עד התיקון. נגזר מהצינור
  שנשלח, ולא נכתב ביד, כדי שההבדל בין השניים יהיה המיקום של ההיטלה בלבד.
- **"מוקדם"** — ב-``match`` שמתקפל, ההפך: ההיטלה מוקדמת אל מיד אחרי ה-``$match`` (``_early``), כדי לראות
  למה ``_latest_per_file_page`` לא עושה את זה שם.

לכל צורה: התוכנית שמונגו בחרה (SBE, כמו בייצור), **כמה בתים המיון שבתוך תוכנית השאילתה מחזיק** —
נמדד במנוע הקלאסי, כי SBE מדווח עליו 0 —, ה-``totalDataSizeSortedBytesEstimate`` של המיונים שהם שלבים
בצינור, והאם הריצה עצמה עוברת או נופלת על שגיאה 292.

**התנאים של Atlas Flex:** תקרת מיון של 32MB (``internalQueryMaxBlockingSortMemoryUsageBytes`` =
33,554,432 — https://www.mongodb.com/docs/atlas/reference/flex-limitations/), ו-``allowDiskUse`` כבוי
(Flex לא תומך בו — אותו עמוד). הסקריפט מציב את התקרה בשרת לזמן הריצה ומחזיר את הערך הקודם בסוף, ומכבה
את ``allowDiskUse`` בצד הלקוח.

**רק מול שרת מקומי שלך.** הסקריפט משנה פרמטרים של השרת כולו — את התקרה, וזמנית גם את
``internalQueryFrameworkControl`` כדי למדוד במנוע הקלאסי — ולכן הוא מסרב לכל כתובת שאין בה בדיוק מארח
אחד, ``127.0.0.1`` או ``localhost``, ומתחבר אליו ישירות (``_uri``, ו-``directConnection`` ב-``main``). הוא
כותב **רק** למסד ``ckmeasure_latest_page``, ומוחק אותו בהתחלה ובסוף. התקרה חוזרת לערך הקודם גם כשמשהו
נכשל באמצע, כולל המחיקה עצמה.

הרצה::

    python scripts/measure_latest_page_sort.py                     # mongodb://127.0.0.1:27017
    python scripts/measure_latest_page_sort.py mongodb://localhost:27018

הכתובת היא ארגומנט ולא משתנה סביבה, כמו ב-``scripts/measure_recycle_bin_pipeline.py``, ומאותה סיבה
הסקריפט מבודד את עצמו מהתצורה של הבוט לפני הייבוא (``_isolate_from_bot_config``).
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DEFAULT_URI = "mongodb://127.0.0.1:27017"
DB_NAME = "ckmeasure_latest_page"
USER_ID = 7
FILES = 900
VERSIONS = 2
#: גוף של 20,000 תווים לגרסה. 900 קבצים בשתי גרסאות הם כ-36MB — מעל תקרת Flex.
BODY = ("def f(x):\n    return x * 2  # שורה בעברית\n" * 600)[:20000]
FLEX_SORT_BYTES = 33_554_432
#: האינדקסים על ``code_snippets`` שהוובאפ יוצר (``ensure_code_snippets_indexes`` ב-``webapp/app.py``), והם
#: שקובעים איזו תוכנית מונגו בוחרת בתגיות, בשפה ובמועדפים. עותק, כי הפונקציה ההיא יוצרת אותם על ה-``db``
#: הגלובלי של הוובאפ ואי אפשר להפנות אותה למסד המדידה. האינדקסים של ``database/manager.py`` — כולל
#: ``idx_snippets_latest_version`` ו-``search_text_idx`` — נוצרים מקוד הייצור עצמו (``_seed``).
WEBAPP_INDEXES = [
    ([("user_id", 1), ("programming_language", 1)], "user_lang"),
    ([("user_id", 1), ("tags", 1)], "user_tags"),
    ([("user_id", 1), ("is_favorite", 1)], "user_favorite"),
    ([("user_id", 1), ("updated_at", -1)], "user_updated_at"),
    ([("user_id", 1), ("is_favorite", 1), ("favorited_at", -1)], "user_favorite_favorited_at"),
]


_REFUSAL = ("סירוב: הסקריפט משנה פרמטרים של השרת כולו, ולכן רץ רק מול מארח מקומי אחד — 127.0.0.1 או localhost —"
            " בכתובת mongodb:// בלי רשימת מארחים.")
_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost"})


def _uri() -> str:
    """הכתובת מה-argv — רק אם יש בה מארח אחד, והוא מקומי.

    ``urlsplit(uri).hostname`` לבדו לא מספיק: ב-``mongodb://localhost:27017,remote.example:27017`` הוא מחזיר
    את המארח הראשון בלבד. לכן הרשימה המלאה נקראת מ-``parse_uri`` של pymongo (``nodelist``). ``mongodb+srv://``
    נדחה **לפני** הפירסור, כי ``parse_uri`` מבצע עליו שאילתות DNS (``_parse_srv`` ב-
    ``pymongo/synchronous/uri_parser.py``, pymongo 4.15.3), וה-SRV יכול להפנות לכל מארח. והודעת הכשל של
    הפירסור לא מודפסת: ``InvalidURI`` כולל בחלק מהמקרים את קטע המארחים עם הסיסמה (``_validate_uri`` ב-
    ``pymongo/uri_parser_shared.py``). גם מארח מקומי אחד יכול להיות חבר ב-replica set — מפני זה מגן
    ``directConnection=True`` ב-``main``.
    """
    from pymongo.errors import ConfigurationError, InvalidURI
    from pymongo.uri_parser import parse_uri

    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    uri = args[0] if args else DEFAULT_URI
    if uri.partition("://")[0] != "mongodb":
        raise SystemExit(_REFUSAL)
    try:
        nodes = parse_uri(uri)["nodelist"]
    except (InvalidURI, ConfigurationError):
        raise SystemExit(_REFUSAL) from None
    if len(nodes) != 1 or str(nodes[0][0]).lower() not in _LOCAL_HOSTS:
        raise SystemExit(_REFUSAL)
    return uri


def _isolate_from_bot_config() -> None:
    """לפני ``from database.repository import ...`` — אותה צורה ואותן סיבות של
    ``scripts/measure_recycle_bin_pipeline.py``: ``DISABLE_DB`` כדי שהמופע הגלובלי של ``database`` לא יתחבר
    ולא ייצור אינדקסים במסד ברירת המחדל, וערכי דמה ל-``config``. הכתובת הנמדדת לא נכנסת לסביבה."""
    os.environ["DISABLE_DB"] = "1"
    os.environ.setdefault("BOT_TOKEN", "measure-latest-page-sort")
    os.environ.setdefault("MONGODB_URL", DEFAULT_URI)


def _seed(db) -> None:
    from database.manager import DatabaseManager

    # האינדקסים של ``database/manager.py`` מקוד הייצור ולא מהעתק של ההגדרה — כמו ב-
    # ``scripts/measure_recycle_bin_pipeline.py``.
    manager = DatabaseManager.__new__(DatabaseManager)
    manager.db = db
    manager.client = None
    DatabaseManager._create_indexes(manager)
    coll = db.code_snippets
    for keys, name in WEBAPP_INDEXES:
        coll.create_index(keys, name=name)
    base = datetime(2026, 10, 1, tzinfo=timezone.utc)
    batch: List[Dict[str, Any]] = []
    for i in range(FILES):
        for version in range(1, VERSIONS + 1):
            batch.append({
                "user_id": USER_ID, "file_name": f"file_{i:04d}.py", "version": version, "is_active": True,
                "code": f"# {i}.{version}\n" + BODY, "programming_language": "python" if i % 4 else "js",
                "description": f"קובץ {i}", "tags": ["repo:me/proj"] if i % 5 else ["x"],
                "is_favorite": i % 3 == 0, "favorited_at": base + timedelta(hours=i) if i % 3 == 0 else None,
                "created_at": base, "updated_at": base + timedelta(minutes=i * 10 + version),
            })
            if len(batch) >= 500:
                coll.insert_many(batch)
                batch = []
    if batch:
        coll.insert_many(batch)


class _FlexRecording:
    """האוסף האמיתי; ``aggregate`` נרשם, ו-``allowDiskUse`` כבוי כמו ב-Flex."""

    def __init__(self, real: Any) -> None:
        self._real = real
        self.pipelines: List[list] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def aggregate(self, pipeline: Any, *args: Any, **kwargs: Any) -> Any:
        self.pipelines.append(list(pipeline))
        kwargs["allowDiskUse"] = False
        return self._real.aggregate(pipeline, *args, **kwargs)


def _record_pipeline(call: Callable[[Any], Any], db: Any) -> Tuple[Optional[list], Optional[str]]:
    """הצינור שהקורא שלח, או ``None`` וסיבה כשהוא לא שלח אף צינור.

    כשל **אחרי** שהצינור נשלח הוא חלק מהמדידה ולא סיבה לעצור: ``_measure`` מריץ את הצינור שוב ומדווח
    ``run: error``. כשל **לפני** — אין מה למדוד, והסיבה חוזרת לקורא במקום להיבלע. רק סוג החריגה, כמו בהודעת
    החיבור: אין כאן צורך בגוף ההודעה כדי להבין שהמדידה לא רצה, והכלל בסקריפט הוא שלא מדפיסים הודעות חריגה.
    """
    from database.repository import Repository

    recording = _FlexRecording(db.code_snippets)
    caught: Optional[BaseException] = None
    try:
        call(Repository(SimpleNamespace(collection=recording, db=db)))
    except Exception as exc:
        caught = exc
    if recording.pipelines:
        return recording.pipelines[0], None
    return None, type(caught).__name__ if caught is not None else "לא נקרא aggregate"


def _legacy(pipeline: List[dict]) -> List[dict]:
    """הצורה שלפני התיקון: ההיטלה שצמודה ל-``$match`` עוברת אל אחרי ה-``$replaceRoot``. צינור שההיטלה
    בו כבר אחרי הקיבוץ (``match`` שמתקפל) חוזר כמו שהוא."""
    names = [next(iter(stage)) for stage in pipeline]
    if names[:2] != ["$match", "$project"] or "$replaceRoot" not in names:
        return list(pipeline)
    rest = list(pipeline[2:])
    at = [next(iter(stage)) for stage in rest].index("$replaceRoot") + 1
    return [pipeline[0], *rest[:at], pipeline[1], *rest[at:]]


def _early(pipeline: List[dict]) -> List[dict]:
    """ההפך, בשביל ``match`` שמתקפל: ההיטלה שאחרי ה-``$replaceRoot`` עוברת אל מיד אחרי ה-``$match``. זו
    הצורה ש-``_latest_per_file_page`` נמנע ממנה שם — כאן רואים מה היא עושה ל-``DISTINCT_SCAN``. להיטלת
    הכללה נוספים ``file_name`` ו-``version``, שהמיון הראשון והקיבוץ צריכים, ולא יורדים אחר כך — כלומר
    התשובה בצורה הזו נושאת שדה נוסף, ואינה נמדדת כאן; נמדדות התוכנית והמיונים."""
    names = [next(iter(stage)) for stage in pipeline]
    if names[:5] != ["$match", "$sort", "$group", "$replaceRoot", "$project"]:
        return list(pipeline)
    projection = dict(pipeline[4]["$project"])
    if any(key != "_id" and value == 1 for key, value in projection.items()):
        projection.setdefault("file_name", 1)
        projection.setdefault("version", 1)
    return [pipeline[0], {"$project": projection}, *pipeline[1:4], *pipeline[5:]]


def _walk(node: Any, visit: Callable[[dict], None]) -> None:
    if isinstance(node, dict):
        visit(node)
        for value in node.values():
            _walk(value, visit)
    elif isinstance(node, list):
        for value in node:
            _walk(value, visit)


def _measure(client, db, pipeline: List[dict]) -> Dict[str, Any]:
    from bson.codec_options import CodecOptions, DatetimeConversion
    from pymongo.errors import OperationFailure

    codec = CodecOptions(datetime_conversion=DatetimeConversion.DATETIME_AUTO, tz_aware=True)
    command = {"aggregate": "code_snippets", "pipeline": pipeline, "cursor": {}}
    out: Dict[str, Any] = {}

    planner = db.command("explain", command, verbosity="queryPlanner", codec_options=codec)
    plan: List[str] = []

    def collect(node: dict) -> None:
        winning = node.get("winningPlan")
        if isinstance(winning, dict):
            def stage(inner: dict) -> None:
                if isinstance(inner.get("stage"), str):
                    plan.append(inner["stage"] + (f"[{inner['indexName']}]" if "indexName" in inner else ""))
            _walk(winning, stage)

    _walk(planner, collect)
    out["plan"] = " / ".join(plan)

    previous = client.admin.command("getParameter", 1, internalQueryFrameworkControl=1)["internalQueryFrameworkControl"]
    client.admin.command("setParameter", 1, internalQueryFrameworkControl="forceClassicEngine")
    try:
        classic = db.command("explain", command, verbosity="executionStats", codec_options=codec)
        in_plan: List[int] = []
        in_pipeline: List[int] = []

        def sizes(node: dict) -> None:
            if node.get("stage") == "SORT" and "totalDataSizeSorted" in node:
                in_plan.append(int(node["totalDataSizeSorted"]))
            if "totalDataSizeSortedBytesEstimate" in node:
                in_pipeline.append(int(node["totalDataSizeSortedBytesEstimate"]))

        _walk(classic, sizes)
        out["sort_in_query_plan_bytes"] = in_plan
        out["sort_stage_bytes"] = in_pipeline
    except OperationFailure as e:
        out["classic_explain_error"] = e.code
    finally:
        client.admin.command("setParameter", 1, internalQueryFrameworkControl=previous)

    try:
        out["run"] = f"ok, {len(list(db.code_snippets.aggregate(pipeline, allowDiskUse=False)))} rows"
    except OperationFailure as e:
        out["run"] = f"error {e.code} ({e.details.get('codeName') if e.details else ''})"
    return out


def main() -> int:
    uri = _uri()
    _isolate_from_bot_config()
    import pymongo
    from pymongo.errors import ConnectionFailure

    # ``directConnection``: גם מארח מקומי אחד יכול להיות חבר ב-replica set, ובלעדיו הלקוח מגלה את שאר
    # החברים ויכול לבחור אחד מהם — כלומר לשנות פרמטרים בשרת אחר. עם ``True`` הוא מתחבר רק למארח שבכתובת
    # (התיעוד של ``MongoClient`` ב-pymongo 4.15.3).
    client = pymongo.MongoClient(uri, tz_aware=True, serverSelectionTimeoutMS=5000, directConnection=True)
    unmeasured: List[str] = []
    try:
        try:
            previous_cap = client.admin.command("getParameter", 1, internalQueryMaxBlockingSortMemoryUsageBytes=1)[
                "internalQueryMaxBlockingSortMemoryUsageBytes"]
        except ConnectionFailure as exc:
            # ``ServerSelectionTimeoutError`` יורש מ-``ConnectionFailure``. סוג החריגה בלבד: הכתובת וגוף ההודעה
            # יכולים לשאת סיסמה. כל כשל אחר — אימות, הרשאה — עולה כמו שהוא.
            print(f"אין חיבור למונגו בכתובת שנמסרה ({type(exc).__name__})")
            return 2
        client.admin.command("setParameter", 1, internalQueryMaxBlockingSortMemoryUsageBytes=FLEX_SORT_BYTES)
        # מכאן הכול בתוך ההגנה: התקרה הוחלפה בשרת כולו, ושום כשל — גם לא במחיקת המסד — לא משאיר אותה כך.
        try:
            client.drop_database(DB_NAME)
            db = client[DB_NAME]
            _seed(db)
            print(f"MongoDB {client.server_info()['version']}, {db.code_snippets.count_documents({})} גרסאות, "
                  f"תקרת מיון {FLEX_SORT_BYTES:,} בתים, allowDiskUse כבוי")
            callers: Dict[str, Callable[[Any], Any]] = {
                # ``_search_code_cached`` ולא ``search_code``: הציבורית בולעת את החריגה ומחזירה ריק.
                "search_code ($text)": lambda r: r._search_code_cached(USER_ID, "return", limit=50),
                "search_code ($text + שפה)": lambda r: r._search_code_cached(
                    USER_ID, "return", programming_language="python", limit=50),
                "get_user_files_by_repo": lambda r: r.get_user_files_by_repo(USER_ID, "repo:me/proj", 1, 50),
                "get_favorites (שלב א)": lambda r: r.get_favorites(USER_ID, limit=50),
                "get_user_file_names (מתקפל)": lambda r: r.get_user_file_names(USER_ID, 1000),
            }
            for name, call in callers.items():
                sent, reason = _record_pipeline(call, db)
                if sent is None:
                    print(f"\n=== {name}: לא נמדד — לא נשלח צינור ({reason})")
                    unmeasured.append(name)
                    continue
                print(f"\n=== {name}")
                shapes = [("נשלח", sent), ("קודם", _legacy(sent)), ("מוקדם", _early(sent))]
                for label, pipeline in shapes:
                    if label != "נשלח" and pipeline == sent:
                        continue
                    print(f"  [{label}] {[next(iter(s)) for s in pipeline]}")
                    for key, value in _measure(client, db, pipeline).items():
                        print(f"      {key}: {value}")
        finally:
            # מקוננים: כשל במחיקה לא מונע את החזרת התקרה, וכשל בשניהם עולה הלאה — הריצה לא מדווחת הצלחה.
            try:
                client.drop_database(DB_NAME)
            finally:
                client.admin.command("setParameter", 1, internalQueryMaxBlockingSortMemoryUsageBytes=previous_cap)
    finally:
        client.close()
    if unmeasured:
        print(f"\nלא נמדדו: {', '.join(unmeasured)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
