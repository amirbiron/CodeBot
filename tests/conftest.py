"""
tests/conftest.py

Auto-load telegram stubs for all tests and provide minimal, safe env defaults.

This file ensures that imports of the optional dependency `python-telegram-bot`
are satisfied by light-weight stubs during tests. Some environments might have
an unrelated top-level package named `tests` on sys.path which could shadow the
local test directory. To make the import resilient, we attempt a regular import
first, then prefer the local `tests` directory on sys.path, and finally fall
back to loading the stub module directly from its file path.
"""

import json
import os
import sys
from pathlib import Path
from typing import List, NamedTuple
import importlib.util
from urllib.parse import urlsplit

import pytest
try:
    from PIL import Image
except ModuleNotFoundError:  # pragma: no cover
    Image = None  # type: ignore[assignment]

# Ensure safe, isolated test environment variables (no external IO)
os.environ.setdefault('DISABLE_ACTIVITY_REPORTER', '1')
os.environ.setdefault('DISABLE_DB', '1')
os.environ.setdefault('BOT_TOKEN', 'x')
os.environ.setdefault('MONGODB_URL', 'mongodb://localhost:27017/test')

# סביבת הבדיקות מצהירה במפורש שלא ממתינים ל-Redis. אף טסט אינו מדבר עם Redis
# אמיתי — כולם משתמשים בכתובת דמה — אבל ``main`` בודק זמינות בסוקט לפני שהוא
# בונה את אחסון ה-rate limiter, ו-``REDIS_URL`` כן מוגדר ב-CI. בלי ההצהרה כאן
# הבדיקה הזו ממתינה את ה-timeout המלא בכל בניית בוט, מול מארח שאינו נענה.
# עד היום זה יצא מהיר במקרה, כי ``tests/config.py`` מאפיל על הקונפיג ואין בו
# את השדות האלה; עכשיו זה כתוב.
os.environ.setdefault('REDIS_CONNECT_TIMEOUT', '0.25')
os.environ.setdefault('REDIS_SOCKET_TIMEOUT', '0.25')

# אותו עיקרון להמתנות שקוד הייצור עושה בכוונה: rate limit בין קריאות ל-GitHub
# (``apply_rate_limit_delay`` ב-``github_menu_handler.py``), retry עם backoff
# (``resilience.py``, ``http_sync.py``), ותקרת ההמתנה לתשובה ב-``http_async.py``. טסט שעובר
# בהן ממתין באמת ועובר, ואיש לא רואה — עד שמישהו קורא דוח זמנים. הערכים נקבעים כאן, ולא ב-env של
# workflow, כדי שיחולו על כל הרצה: ``ci.yml``, ``deploy.yml`` והרצה מקומית. הם לפני ייבוא
# ה-stubs, כי ``resilience.py`` קורא את שלו כבר בזמן הייבוא (``DEFAULT_RETRY_POLICY``).
#
# המתנה אמיתית גם מסתירה באגים, ולא רק עולה זמן: טסט שבודק התנהגות "באותה שנייה" לא מגיע
# אליה כשכל קריאה ממתינה. טסט שהנושא שלו הוא ההשהיה עצמה קובע אותה בעצמו
# (``monkeypatch.setenv``), כמו ב-``tests/test_github_menu_backoff_delay.py``. והשהיה חדשה
# בקוד הייצור מקבלת כאן ערך בדיקה באותו PR, ולא נטרול בקובץ הטסטים שבמקרה שם לב אליה.
#
# השמה ולא ``setdefault`` כמו בשאר הבלוק: כאן אין ערך מבחוץ שהטסטים צריכים לכבד, ו-
# ``setdefault`` היה משאיר ערך שהמעטפת מייצאת — למשל כשמריצים באותה מעטפת גם את הבוט —
# ומחזיר בשקט את ההמתנה האמיתית.
os.environ['GITHUB_API_BASE_DELAY'] = '0'
os.environ['GITHUB_BACKOFF_DELAY'] = '0'
os.environ['HTTP_RESILIENCE_MAX_ATTEMPTS'] = '1'
os.environ['HTTP_RESILIENCE_BACKOFF_BASE'] = '0'
os.environ['HTTP_RESILIENCE_BACKOFF_MAX'] = '0'
os.environ['HTTP_RESILIENCE_JITTER'] = '0'
os.environ['REQUESTS_RETRIES'] = '0'
os.environ['REQUESTS_RETRY_BACKOFF'] = '0'
os.environ['AIOHTTP_TIMEOUT_TOTAL'] = '6'
# השער המשותף לקריאות Gemini ב-``services/embedding_service.py`` — המרווח בין בקשות וה-cooldown
# אחרי 429 — שגם ``SyncEmbeddingClient`` עובר בו. נקראים בזמן הייבוא.
os.environ['EMBEDDING_MIN_INTERVAL_SECONDS'] = '0'
os.environ['EMBEDDING_RATE_LIMIT_COOLDOWN_SECONDS'] = '0'

# ‏``freeze_time`` מקפיא את ``time.monotonic`` **לכל התהליכונים בתהליך**, לא רק לטסט
# שביקש: ב-freezegun 1.5.5 ``time.monotonic`` מוחלף ב-``fake_monotonic``, שמחזיר את
# התאריך המוקפא בשניות (``_get_fake_monotonic`` ב-``freezegun/api.py``), כ-1.79 מיליארד.
# תהליכון רקע שנכנס בחלון הזה לחיפוש שרת של pymongo מחשב לו מועד אחרון מהשעון המזויף,
# ואחרי שההקפאה נגמרת השעון האמיתי (זמן מאז עליית המכונה) לעולם לא מגיע אליו: החיפוש
# לא מוותר, וכל מה שהתהליכון מחזיק נשאר תפוס. כך נתקעו ב-CI של #3585 טסטים שחיכו ל-
# ``_DB_INIT_LOCK``. ‏``pymongo`` ברשימת ההתעלמות של freezegun רואה תמיד שעון אמיתי —
# לאף טסט אין סיבה להקפיא את הזמן של הדרייבר. שוחזר: חיפוש שהתחיל בתוך ``freeze_time``
# מול מארח שאינו נפתר עם תקרה של 0.5 שניות עדיין רץ אחרי 6 שניות, ועם ההתעלמות הוא
# מוותר אחרי 0.5 כמו בלי הקפאה (``tests/test_freezegun_leaves_the_mongo_driver_clock_alone.py``).
try:
    import freezegun
except ModuleNotFoundError:  # pragma: no cover
    # סביבה בלי freezegun היא גם סביבה שאין בה ``freeze_time``, ואין מה להגדיר.
    freezegun = None  # type: ignore[assignment]
else:
    freezegun.configure(extend_ignore_list=["pymongo"])

# Import stubs so any import of `telegram` succeeds in tests
try:
    import tests._telegram_stubs  # noqa: F401
except ModuleNotFoundError:
    # Prefer the project root (parent of tests dir) on sys.path to avoid
    # shadowing by unrelated top-level `tests` packages
    tests_dir = Path(__file__).parent
    project_root = tests_dir.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    # If a conflicting top-level `tests` package is already imported from a
    # different location, clear it so imports will resolve against our local
    # namespace package at project_root/tests.
    existing = sys.modules.get('tests')
    if existing is not None:
        tests_dir_str = str(tests_dir)
        module_paths = []
        pkg_path = getattr(existing, '__path__', None)
        if pkg_path is not None:
            try:
                module_paths = [str(p) for p in pkg_path]
            except Exception:
                module_paths = []
        module_file = getattr(existing, '__file__', None)
        # If our local tests directory is not among the package paths, it's a conflict
        if (tests_dir_str not in module_paths) and (not module_file or tests_dir_str not in module_file):
            sys.modules.pop('tests', None)
    try:
        import tests._telegram_stubs  # noqa: F401
    except ModuleNotFoundError:
        # Hard fallback: load the stub module directly from file
        stubs_path = tests_dir / "_telegram_stubs.py"
        spec = importlib.util.spec_from_file_location("tests._telegram_stubs", stubs_path)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            sys.modules["tests._telegram_stubs"] = module
            spec.loader.exec_module(module)  # type: ignore[union-attr]
        else:
            # If we cannot even locate the file, re-raise the original error
            raise


def pytest_configure(config):
    """רושם את בידוד ה-Sentry (``tests/_sentry_isolation.py``) לכל הבדיקות בריצה.

    הקובץ הזה נטען בכל ריצה שאוספת בדיקות מתוך ``tests/``, כולל הריצה המלאה.

    **פלאגין רשום ולא hook שכתוב כאן.** hook שמוגדר ב-conftest שאינו בשורש חל
    רק על בדיקות שמתחת לתיקייה שלו — ``Session.gethookproxy`` מסנן את השאר
    (pytest 8.4.2) — ובריצה הזאת נאספות גם בדיקות מחוץ ל-``tests/``, כי
    ``testpaths`` ב-``pytest.ini`` כולל את ``.``. פלאגין שנרשם ב-
    ``pluginmanager.register`` חל על כל בדיקה.

    ``tests/`` נמצאת ב-``sys.path`` כי pytest מכניס אותה לפני שהוא טוען את
    הקובץ הזה (מצב הייבוא ``prepend``), ומאותה סיבה הבדיקות מייבאות את
    ``_fake_mongo`` בשמו.
    """
    import _sentry_isolation

    if not config.pluginmanager.is_registered(_sentry_isolation):
        config.pluginmanager.register(_sentry_isolation, "codebot-sentry-isolation")


@pytest.fixture(scope="session", autouse=True)
def initialize_pillow_codecs():
    """מניעת Race Condition בטעינת פורמטים (PNG) בזמן ריצה מקבילית."""
    if Image is None:
        return
    Image.init()


# ── הפנקס של תקרת התשובה: נרשם רק מה שהלקוח קיבל ────────────────────────


def _sent_answers(result):
    """התשובות כפי שנשלחו — בלוקי הטקסט של JSON, ו-``structuredContent`` כשאין בלוק כזה."""
    content, structured = result, None
    if isinstance(result, tuple):
        content, structured = result[0], result[1]
    elif hasattr(result, "content"):  # ``CallToolResult``
        content, structured = result.content, getattr(result, "structuredContent", None)
    elif isinstance(result, dict):
        return [result]
    answers = []
    for block in content or ():
        try:
            answers.append(json.loads(getattr(block, "text", "")))
        except ValueError:
            continue  # בלוק שאינו JSON אינו תשובה של הכלים האלה, ואין בו מה לספור
    if not answers and isinstance(structured, dict):
        answers.append(structured)
    return answers


def _answer_size_markers(node, too_large, counts):
    """``answer_too_large`` (``bytes``, ``max``) שבתשובה, ומספר סימני החיתוך בתקציב שבה."""
    if isinstance(node, dict):
        if node.get("error") == "answer_too_large":
            too_large.append((node.get("bytes"), node.get("max")))
        for key, value in node.items():
            if key.endswith("_truncated") and value is True:
                counts["flags"] += 1
            _answer_size_markers(value, too_large, counts)
    elif isinstance(node, list):
        for value in node:
            _answer_size_markers(value, too_large, counts)
    elif node == "byte_budget":
        counts["reasons"] += 1


def _check_fits_against_sent(name, fits, result):
    """האינווריאנט של ``answer_fit``: הפנקס של הקריאה מתאר את התשובה שיצאה — ולא אחרת.

    * כל ``answer_too_large`` בפנקס הוא סירוב שנשלח, באותם ``bytes`` ו-``max`` — וכל סירוב
      כזה שנשלח נמצא בפנקס. אחד לאחד.
    * כל חיתוך ``byte_budget`` בפנקס נושא סימן בתשובה: ``"byte_budget"`` כערך
      (``truncation_reason``, ``unread_reason``) או דגל ``*_truncated`` דלוק — ``fit_lists``
      מסמן ברשימה עצמה. וכל ``"byte_budget"`` שנשלח נמצא בפנקס. דגלים אינם נספרים בכיוון
      הזה: חלקם נדלקים מתקרה במספר פריטים, או מ-``fit_refusal``, שאינם נרשמים.
    """
    too_large, counts = [], {"flags": 0, "reasons": 0}
    for answer in _sent_answers(result):
        _answer_size_markers(answer, too_large, counts)
    recorded = sorted(((numbers.get("bytes"), numbers.get("max")) for code, numbers in fits
                       if code == "answer_too_large"), key=repr)
    assert recorded == sorted(too_large, key=repr), (
        f"{name}: the ledger's answer_too_large {recorded} is not what was sent {too_large}")
    cuts = sum(1 for code, _ in fits if code == "byte_budget")
    assert counts["reasons"] <= cuts <= counts["reasons"] + counts["flags"], (
        f"{name}: {cuts} byte_budget cut(s) in the ledger, but the answer that went out carries "
        f"{counts['reasons']} byte_budget reason(s) and {counts['flags']} *_truncated flag(s)")


@pytest.fixture(autouse=True)
def _fresh_webapp_rate_limits():
    """כל טסט מתחיל בלי בקשות שנספרו מול המגבלה הגורפת של הוובאפ (``default_limits`` של ``limiter`` ב-``webapp/app.py``).

    ‏``limiter`` נבנה פעם אחת, בייבוא של ``webapp.app``, וכשאין ``REDIS_URL`` האחסון שלו בזיכרון התהליך
    (``memory://``) — כלומר כל הבקשות של כל הטסטים שרצים באותו תהליך נספרות יחד מול "50 per hour". טסט שמשתמש
    שאינו פטור שולח בו בקשות קיבל 429 במקום התשובה שהוא בודק, רק כי טסטים אחרים רצו לפניו באותו תהליך: כך נפלו
    הטסטים של הראוט ב-``tests/test_file_ask_service.py`` כשרצו אחרי ``tests/test_md_ask_browser.py`` (נמדד
    ב-3.12.2026, בהרצה מקומית של שני הקבצים יחד). ספירה בתוך אותו טסט נשארת, ולכן טסט שבודק את המגבלה עצמה לא
    מושפע.

    **רק אחסון בזיכרון מתאפס.** ב-CI ``REDIS_URL`` מוגדר (``ci.yml``), ושם האחסון של המגביל הוא Redis — איפוס שלו
    היה פונה לרשת מכל טסט. פעיל רק כש-``webapp.app`` כבר מיובא — שאר הטסטים אינם נוגעים בו — ו-``getattr`` כי טסט
    יכול להציב במקום המודול דמה בלי ``limiter``.
    """
    wa = sys.modules.get("webapp.app")
    limiter = getattr(wa, "limiter", None) if wa is not None else None
    if limiter is not None:
        from limits.storage import MemoryStorage

        if isinstance(limiter.storage, MemoryStorage):
            limiter.storage.reset()
    yield


@pytest.fixture(autouse=True)
def answer_fits_match_what_was_sent():
    """כל ``call_tool`` בטסטים נבדק מול הכלל של ``answer_fit.attempt``: נרשם רק מה שיצא.

    הפנקס של קריאה (``answer_fit.recording``) הוא מה ששורת ``answer_size_fit`` מדווחת, והכלל
    כתוב ליד ``answer_fit.attempt``: מה שנחתך או סורב בתשובה שאחר כך נזרקה — ניסיון של
    ``_fit_with_file_meta``, פריט באץ' שעבר ל-``unread`` או הוחלף ב-``item_too_large``, תשובה
    שהרשת החליפה — אינו נכנס אליו. מסלול חדש שכותב לפנקס לפני שידוע אם התשובה יוצאת נופל
    כאן, בכל טסט שעובר בו, ולא רק בטסט שנכתב עליו. פעיל רק כששרת ה-MCP כבר מיובא — שאר
    הטסטים אינם נוגעים בו.

    **``MonkeyPatch`` פרטי, ולא הפיקסצ'ר ``monkeypatch``.** פיקסצ'ר אוטומטי שמבקש את
    ``monkeypatch`` יוצר אותו לפני כל פיקסצ'ר אוטומטי של מודול, ולכן גם משחזר אחריהם — והסדר
    הזה משתנה לכל הטסטים. ``test_measure_md_parse_cost_script.py`` נפל על זה: ``_cpu_mask_restored``
    קרא ל-``os.sched_setaffinity`` לפני שה-``monkeypatch`` של הטסט החזיר אותה.
    """
    srv = sys.modules.get("mcp_server.server")
    if srv is None:
        yield
        return
    import contextlib
    import contextvars

    from mcp_server import answer_fit

    ledgers = contextvars.ContextVar("test_answer_fit_ledgers", default=None)
    real_recording = answer_fit.recording
    real_call_tool = srv.AdminAwareFastMCP.call_tool

    @contextlib.contextmanager
    def watched_recording():
        with real_recording() as fits:
            holder = ledgers.get()
            if holder is not None:
                holder.append(fits)
            yield fits

    async def checked_call_tool(self, name, arguments, *args, **kwargs):
        holder = []
        token = ledgers.set(holder)
        try:
            result = await real_call_tool(self, name, arguments, *args, **kwargs)
        finally:
            ledgers.reset(token)
        for fits in holder:
            _check_fits_against_sent(name, fits, result)
        return result

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(answer_fit, "recording", watched_recording)
        patch.setattr(srv.AdminAwareFastMCP, "call_tool", checked_call_tool)
        yield


# ── מונגו ייעודי לבדיקות שמריצות את הראוטים באמת ─────────────────────────


def _test_mongo_uri() -> "str | None":
    r"""כתובת מונגו לבדיקות שאינן יכולות לרוץ מול סטאב.

    **משתנה ייעודי ולא נפילה ל-**\ ``MONGODB_URL``: שורה 29 בקובץ הזה
    עושה ``os.environ.setdefault('MONGODB_URL', 'mongodb://localhost:27017/test')``,
    כלומר הוא **תמיד** מוגדר בבדיקות — לערך דמה. נפילה אליו הייתה
    גורמת לכל בדיקה לחכות 30 שניות לכתובת שאין מאחוריה שרת, ואז
    להיכשל; ו-``--maxfail=1`` היה עוצר את כל החבילה.

    ב-CI המשתנה מוגדר במפורש בג'וב, ולכן הבדיקות **כן** רצות שם.

    נקרא כפונקציה ולא כקבוע ברמת המודול, כדי שבדיקה שמשנה ``ENV``
    בזמן ריצה תיקרא נכון.
    """
    return os.getenv("NOTE_FONTS_TEST_MONGO_URI")


#: תוצאת בדיקת הנגישות, לפי URI. הבדיקה עולה כשנייה, והפיקסצ'ר רץ לכל
#: בדיקה — בלי מטמון היו עשרים ומשהו בדיקות כפול הבדיקה הזו.
#: ``test_note_boards_mongo`` מקבל את זה בחינם כי הוא משתמש ב-``pytestmark``
#: שנבדק פעם אחת בטעינת המודול.
_MONGO_REACHABLE: "dict[str, bool]" = {}


def _server_is_reachable(url: str) -> bool:
    """האם יש שרת בקצה השני.

    **זה לא נימוס, זה מה שמונע נפילת חבילה.** בג'וב ``unit-tests``
    השירות ``mongodb`` מוגדר בלי ``ports:`` והג'וב אינו רץ בקונטיינר,
    ולכן שם המארח אינו נפתר כלל: ``[Errno -3] Temporary failure in name
    resolution``. בלי הבדיקה הזו הפיקסצ'ר זורק, פיקסצ'ר שזורק הוא
    ``ERROR``, ו-``--maxfail=1`` ב-``pytest.ini`` הופך שגיאה אחת
    לעצירת כל ההרצה. זה קרה: 23 שגיאות בבנייה אחת.

    הדפוס לקוח מ-``tests/test_note_boards_mongo.py:45``.
    """
    if url in _MONGO_REACHABLE:
        return _MONGO_REACHABLE[url]
    try:
        import pymongo

        client = pymongo.MongoClient(url, serverSelectionTimeoutMS=2000)
        try:
            client.admin.command("ping")
            ok = True
        finally:
            client.close()
    except Exception:
        ok = False
    _MONGO_REACHABLE[url] = ok
    return ok


@pytest.fixture
def wired_mongo(request):
    """מפנה את ``webapp.app`` למסד ייעודי, ומחזיר הכול בסיום.

    **הדילוג חי כאן ולא ב-marker מיובא.** ``claude-md-snippets/testing.md``
    אוסר לייבא מ-``conftest`` — pytest מוצא פיקסצ'רים לבד, וייבוא מריץ את
    המודול פעם שנייה. הניסיון הראשון ייבא מכאן ``requires_test_mongo``,
    וזה בדיוק מה שהפיל את איסוף הבדיקות ב-CI.

    ``DATABASE_NAME`` נדרס ולא רק ה-URI: ``get_db`` מחזיר
    ``client[DATABASE_NAME]``, וברירת המחדל היא ``code_keeper_bot``.
    בלי הדריסה, ``drop_database`` מוחק מסד שאיש אינו פותח, ואילו
    ``delete_many`` ו-``insert_one`` פוגעים במסד **האמיתי**.

    שם המסד נגזר משם קובץ הבדיקה, כדי ששני קבצים באותה הרצה לא ידרסו
    זה את זה, **וגם ממזהה ה-worker** כשרצים במקביל.

    למה גם ה-worker: היום ``ci.yml`` מריץ ``--dist=loadscope``, ובמצב הזה
    כל הבדיקות של מודול אחד רצות באותו worker — נמדד מול xdist 3.8.0,
    ובריצת בקרה עם ``--dist=load`` אותו מודול התפצל בין ארבעה workers.
    כלומר שם לפי קובץ בלבד מספיק **רק כל עוד הדגל הזה נשאר**, והוא חי
    בקובץ אחר לגמרי. מעבר ל-``--dist=load`` היה שולח שני workers לאותו
    מסד, כשכל אחד מריץ ``drop_database`` ו-``delete_many`` בתחילת בדיקה —
    כלומר מוחק את הנתונים של השני באמצע הריצה שלו. השם נעשה עצמאי מהדגל.
    """
    import pymongo

    uri = _test_mongo_uri()
    if not uri:
        pytest.skip("דורש מונגו אמיתי; הגדירו NOTE_FONTS_TEST_MONGO_URI")
    if not _server_is_reachable(uri):
        pytest.skip(f"מונגו אינו נגיש ב-{uri}")

    import webapp.app as wa

    # ``PYTEST_XDIST_WORKER`` (למשל ``gw0``) קיים רק תחת xdist — בהרצה
    # רגילה הוא חסר, והשם נשאר בדיוק כפי שהיה.
    _worker = os.environ.get("PYTEST_XDIST_WORKER", "")
    db_name = "cktest_" + Path(str(request.node.fspath)).stem
    if _worker:
        db_name += "_" + _worker
    previous = (wa.MONGODB_URL, wa.DATABASE_NAME, wa.client, wa.db,
                wa.app.config.get("TESTING"))

    # הלקוח הזה נפתח כאן ולכן נסגר כאן. הוא **אינו** ``wa.client``.
    # timeout קצר: כתובת שגויה תיכשל מיד עם הודעה ברורה, במקום לתלות
    # כל בדיקה 30 שניות ואז להפיל את החבילה דרך ``--maxfail=1``.
    cleaner = pymongo.MongoClient(uri, serverSelectionTimeoutMS=5000)
    try:
        cleaner.drop_database(db_name)
    finally:
        cleaner.close()

    wa.MONGODB_URL = uri
    wa.DATABASE_NAME = db_name
    wa.client = None
    wa.db = None
    wa.app.config["TESTING"] = True
    try:
        yield wa
    finally:
        # **``wa.client`` לא נסגר כאן, במכוון.** הוא גלובל משותף, וקוד
        # אחר בתהליך מחזיק הפניות אליו ואל ``wa.db`` שנגזר ממנו. סגירתו
        # הפילה את ``get_db`` בבדיקות מאוחרות יותר עם
        # ``InvalidOperation: Cannot use MongoClient after close`` —
        # וזה מה שהפיל את איסוף הבדיקות ב-CI. השחזור של ההפניות מספיק;
        # הלקוח שנוצר כאן נאסף כרגיל כשאיש לא מחזיק בו.
        created_client = wa.client
        (wa.MONGODB_URL, wa.DATABASE_NAME, wa.client, wa.db,
         _prev_testing) = previous
        if created_client is not None and created_client is not previous[2]:
            created_client.close()
        if _prev_testing is None:
            wa.app.config.pop("TESTING", None)
        else:
            wa.app.config["TESTING"] = _prev_testing


# ---------------------------------------------------------------------------
# תשתית משותפת לבדיקות דפדפן (Playwright)
#
# הפיקסצ'רים כאן יושבים ב-``conftest.py`` ולא בקבצי הטסט, כי pytest מוצא אותם
# לבד — **בלי ייבוא בין קבצי טסט**, שהוא הדבר שכבר הפיל כאן CI פעם אחת.
# קודם כל קובץ דפדפן החזיק עותק משלו של אותן ~60 שורות (הרמת שרת, עוגיית
# אדמין, המתנה לבריאות, איתור Chromium), וכל תיקון היה צריך להשתכפל.
#
# ``tests/test_admin_mcp_tabs_browser.py`` **אינו** משתמש בהם, במכוון: הוא
# מזייף את ``get_mcp_analytics_service`` לפני שהשרת מתחיל להגיש, ולכן הוא
# צריך שליטה על סדר ההקמה. הוא מחזיק עותק משלו, וזה מתועד שם.
# ---------------------------------------------------------------------------


def _locate_chromium():
    """נתיב ל-Chromium מותקן, או ``None`` — ואז בדיקת הדפדפן מדולגת בשקט."""
    root_env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
    root = Path(root_env) if root_env else None
    if root and root.is_dir():
        # **שתי צורות של תיקיית הדפדפן.** ``chrome-linux`` היא הצורה הישנה; בנייה של Chrome for Testing
        # יושבת ב-``chrome-linux64`` — נמדד בסביבת הענן ב-14.11.2026: ``chromium-1243/chrome-linux64/chrome``
        # (כרומיום 153). בלי הצורה השנייה הנתיב לא נמצא, ההרמה בלי נתיב מחפשת בנייה אחרת ונכשלת, וכל בדיקות
        # הדפדפן בסביבה כזו מדולגות.
        for layout in ("chromium*/chrome-linux/chrome", "chromium*/chrome-linux64/chrome"):
            for candidate in sorted(root.glob(layout)):
                if candidate.exists():
                    return str(candidate)
    return None


#: תשובות ברירת מחדל שפירות ל-endpoints של הפרופיילר, בצורה המינימלית
#: שה-JS של הדשבורד צורך (``loadSummary`` קורא ``total_slow_queries``,
#: ``avg_execution_time_ms``, ``collections_affected``, ``unique_patterns``;
#: ``renderSlowQueriesTable`` עושה ``forEach`` על ``data``).
_PROFILER_STUB_RESPONSES = {
    "/api/profiler/summary": {
        "status": "success",
        "data": {
            "total_slow_queries": 0,
            "avg_execution_time_ms": 0,
            "collections_affected": [],
            "unique_patterns": 0,
        },
    },
    "/api/profiler/slow-queries": {"status": "success", "data": [], "count": 0},
}


def _port_nobody_listens_on() -> int:
    """פורט ב-127.0.0.1 שאיש אינו מאזין בו: נפתח כדי לקבל מספר, ונסגר מיד."""
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def real_ptb_probe_env(tmp_path) -> "dict[str, str]":
    """הסביבה של פרוב שמריץ את ``main.py`` מול python-telegram-bot האמיתי בתת-תהליך — מפורשת, ולא עותק של ``os.environ``.

    משותפת ל-``tests/test_main_startup_with_real_ptb.py`` ול-``tests/test_telegram_polling_health_e2e.py``; טסט שצריך
    משהו נוסף מוסיף אותו לעותק משלו. עותק של ``os.environ`` היה מעביר לבוט כל מפתח שנמצא בסביבה של מי שמריץ (ב-CI,
    למשל, ``GITHUB_TOKEN``), והבוט פונה איתם בעלייה לשירותים אמיתיים. מאותה סיבה ``cwd`` של תת-התהליך צריך להיות
    ``tmp_path``: ``config`` קורא את ``.env`` מהתיקייה הנוכחית.

    **המסד.** ``MONGODB_URL`` מצביע על פורט שאיש אינו מאזין בו. לכתיבה זה אותו כשל כמו "No primary available for
    writes" (ההסבר המלא ב-docstring של ``tests/test_main_startup_with_real_ptb.py``).
    """
    home = tmp_path / "home"
    home.mkdir()
    return {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
        "TMPDIR": str(tmp_path),
        "PYTHONIOENCODING": "utf-8",
        "BOT_TOKEN": "0:probe",
        # ``DISABLE_DB`` אינו מוגדר, כמו בפרודקשן. ``tests/conftest.py`` מגדיר אותו לסוויטה, ותת-התהליך
        # אינו יורש ממנה.
        "MONGODB_URL": f"mongodb://127.0.0.1:{_port_nobody_listens_on()}/?tls=true",
        # המתנות קצרות לרכיבים שנוגעים במסד בעלייה ואינם הנושא כאן: מנהל המסד הגלובלי
        # (``database/manager.py``) ו-``services/db_provider.py``.
        "MONGODB_SERVER_SELECTION_TIMEOUT_MS": "300",
        "MONGODB_CONNECT_MAX_RETRIES": "1",
        # ``setup_bot_data`` בודק בעלייה את מודל ה-embedding (``maybe_upgrade_embedding_model_on_startup``),
        # וזה פונה למסד ול-Gemini — שוב לא הנושא כאן, ומאריך את העלייה.
        "SEMANTIC_SEARCH_ENABLED": "false",
        "DISABLE_ACTIVITY_REPORTER": "1",
        "CODEBOT_DISABLE_GEVENT_PATCH": "1",
    }


@pytest.fixture
def stub_profiler_api():
    """מחזיר פונקציה שמתקינה יירוט **כללי** לכל ``/api/profiler/`` על עמוד.

    למה כללי ולא ראוט לכל endpoint: הדשבורד יורה ב-``DOMContentLoaded`` גם
    ``loadSummary()`` וגם ``refreshSlowQueries()``, ובנוסף מחזיק
    ``setInterval(loadSummary, 30000)``. יירוט לפי רשימה נשבר בשקט ברגע
    שהעמוד יוסיף fetch נוסף, והבקשה יוצאת לשרת האמיתי ומגיעה למסד הנתונים —
    שם היא נבלעת ב-``catch`` של ה-JS ואיש לא רואה.

    **סדר הרישום:** יש לקרוא לזה **לפני** רישום ראוטים ספציפיים. אומת במקור
    של playwright 1.62.0 (``_impl/_page.py``): ``route`` עושה
    ``self._routes.insert(0, ...)`` ו-``_on_route`` לוקח את ההתאמה הראשונה,
    כלומר **הראוט שנרשם אחרון מנצח**.
    """
    def _install(page):
        def _handle(route):
            path = urlsplit(route.request.url).path
            body = _PROFILER_STUB_RESPONSES.get(path, {"status": "success", "data": {}})
            route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

        page.route("**/api/profiler/**", _handle)

    return _install


#: הקידומת שהודעת דילוג נושאת ב-``longrepr``. מקור: ``_pytest/reports.py``
#: בגרסה המותקנת — לדילוג, ``longrepr`` הוא ``(נתיב, שורה, הודעה)``,
#: וההודעה מגיעה מ-``_getreprcrash`` עם הקידומת הזאת.
_SKIP_PREFIX = "Skipped: "


@pytest.fixture(scope="session")
def chromium_executable():
    """ה-Chromium שבדיקות הדפדפן ישתמשו בו — ואם אין כזה, הן מדולגות **כאן**.

    מחזיר נתיב, או ``None`` שפירושו "תן ל-Playwright לחפש בעצמו".

    **ההכרעה נעשית פעם אחת לכל הריצה, וזה תיקון שורש ולא אופטימיזציה.**
    "יש דפדפן או אין" היא עובדה אחת על הסביבה, קבועה לאורך כל הסשן. עד
    כאן היא נגזרה מחדש בכל בדיקה, וכל גזירה עברה דרך הרמת תהליך דרייבר
    של Playwright ותפיסת חריגה. נמדד על שבעת קובצי הדפדפן כשאין דפדפן:
    **66 בדיקות, 28.50 שניות, 66 הרמות של תהליך דרייבר, ואפס בדיקות
    שרצו.**

    **ולמה הצורה ההיא לא רק בזבזה זמן.** מסלול שנשען על חריגה מטופל היטב
    כשהחריגה נזרקת, ואינו מטופל בכלל כשהמסלול פשוט **אינו חוזר**. וזה
    קרה: בריצת CI על פייתון 3.12, בקובץ אחד עשר בדיקות שנשענות על
    ``dashboard`` דולגו כרגיל, ובדיקה אחת שנשענת על ``racing_dashboard``
    לא חזרה — היא נתקעה, חצתה את ``timeout`` שב-``pytest.ini`` והרג עובד
    xdist שלם, ושתי אחיותיה לא רצו בכלל. **ואותה בדיקה בדיוק דולגה על
    פייתון 3.11 באותה ריצה ועל אותו קוד**, כלומר השומר היה קיים ולא היה
    אמין. הכרעה אחת מסירה את התנאי המקדים: אין דפדפן ← אף אחד אינו מרים
    תהליך, ולכן אין חלון שבו תקיעה כזאת יכולה לקרות.

    **מה שלא אומת, ונאמר במפורש:** לא שוחזרה כאן התקיעה עצמה, ולכן
    **המנגנון הפנימי שלה אינו מוכח** — על פייתון 3.11 בקונטיינר הפיתוח
    כל 13 הבדיקות בקובץ ההוא דולגו ב-11.29 שניות בלי להיתקע. התיקון כאן
    אינו נשען על אותו מנגנון אלא על ההכרעה שקדמה לו.

    **והשומרים המקומיים בקובצי הבדיקות נשארים במקומם ואינם מיותרים.**
    השער הזה עונה על "האם יש דפדפן בסביבה הזאת", והם עונים על "האם
    ההרמה **הזאת** נכשלה" — כשל חולף בזמן ריצה, אחרי שהשער כבר אמר כן.
    """
    playwright = pytest.importorskip(
        "playwright.sync_api", reason="playwright אינו מותקן"
    )
    executable = _locate_chromium()
    try:
        with playwright.sync_playwright() as pw:
            browser = (
                pw.chromium.launch(executable_path=executable)
                if executable
                else pw.chromium.launch()
            )
            browser.close()
    except Exception as exc:  # pragma: no cover - תלוי בסביבה
        # **הסיבה נמסרת ל-pytest ולא נרשמת בשום מקום נוסף.** גרסה קודמת
        # דחפה אותה גם למשתנה ברמת המודול, וזה בדיוק המקור שלא עבד
        # בתצורה שה-CI מריץ — הנימוק המלא ב-``_browser_skip_reason``.
        # הטקסט המלא נכנס כאן במכוון: ``pytest -rs`` מציג אותו, ושורת
        # הסיכום חותכת אותו לשורה הראשונה בעצמה.
        pytest.skip(f"אין Chromium שאפשר להרים: {exc}")
    return executable


def _browser_skip_reason(terminalreporter) -> str:
    """הסיבה שבדיקות הדפדפן דולגו, מדיווחי הדילוג של pytest.

    **מקור אחד ולא שניים, וזה שורש התיקון.** הגרסה הקודמת החזיקה גם
    משתנה ברמת המודול שהפיקסצ'ר ממלא, וגם קריאה מהדיווחים — ודווקא
    הראשון הוא שלא עבד בתצורה שה-CI מריץ: תחת ``pytest -n auto`` הפיקסצ'ר
    רץ ב-worker ו-``pytest_terminal_summary`` רץ ב-controller, ושם המשתנה
    ריק לעולם. נמדד על קובץ דפדפן אחד בלי דפדפן: בלי ``-n`` השורה נכתבת,
    ועם ``-n 2 --dist=loadscope`` הריצה מסתיימת ב-``4 skipped`` בלי שום
    אזכור של הסוויטה.

    **שתי צורות דילוג, ושתיהן נחוצות.** מקור: ``_pytest/reports.py``
    ו-``_pytest/runner.py``, שם ``CollectReport.when`` הוא ``"collect"``
    ו-``TestReport.when`` הוא אחד מ-``setup``/``call``/``teardown``:

    - חבילת ``playwright`` חסרה לגמרי ← ``pytest.importorskip`` בזמן
      האיסוף ← ``when == "collect"``, והמזהה הוא הקובץ.
    - החבילה מותקנת והדפדפן חסר ← הפיקסצ'ר מדלג ← ``when == "setup"``,
      והמזהה הוא ``קובץ::בדיקה``.

    **והצורה השנייה היא זו שה-CI מגיע אליה**, ולכן היא שחייבת לעבוד:
    ``requirements/base.txt`` מצמיד ``playwright``, ואין באף workflow
    שלב שמתקין דפדפן. הסינון הקודם דרש ``when == "collect"`` ומזהה
    שנגמר ב-``_browser.py``, ושתי הדרישות דוחות אותה.

    בשתי הצורות ``longrepr`` הוא tuple של שלושה שהאיבר השלישי הוא
    ההודעה. **אומת בהרצה על ``pytest 8.4.2`` עם ``pytest-xdist 3.8.0``**
    — הגרסאות שמוצהרות ב-``requirements/development.txt`` וש-CI מתקין,
    ולא אלה שמותקנות בקונטיינר הפיתוח — עם ``-n 2 --dist=loadscope``
    ובלעדיו, ובשני המצבים שלושת הדיווחים הגיעו זהים.

    ההודעה נחתכת לשורה הראשונה, כי Playwright מחזיר אחריה תיבת ASCII בת
    עשר שורות עם הוראות התקנה, ותיבה כזאת בתוך שורת סיכום הופכת אותה
    לבלתי קריאה. הטקסט המלא נשאר בסיבת הדילוג, ו-``pytest -rs`` מציג אותו.
    """
    for report in terminalreporter.stats.get("skipped", []):
        if getattr(report, "when", None) not in ("collect", "setup"):
            continue
        if "_browser.py" not in (getattr(report, "nodeid", "") or ""):
            continue
        longrepr = getattr(report, "longrepr", None)
        # דורש את הצורה המדויקת ולא ``str(longrepr)``: על ``None`` ההמרה
        # מחזירה ``"None"``, שהוא truthy, ואז שורת הסיכום מדווחת
        # "הסיבה: None" — דיווח שגרוע מהיעדרו.
        if not (isinstance(longrepr, tuple) and len(longrepr) == 3):
            continue
        message = str(longrepr[2]).removeprefix(_SKIP_PREFIX).strip()
        if message:
            return message.split("\n")[0]
    return ""


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    """אומר בקול שבדיקות הדפדפן דולגו, במקום להשאיר את זה בין מאות ``s``.

    **הדיווח הוא חלק מהתיקון ולא קוסמטיקה.** דילוג שקט של סוויטה שלמה
    נראה זהה לדילוג של בדיקה בודדת, ולכן אי אפשר לדעת שהכיסוי ירד לאפס.
    ב-CI של הריפו הזה אין שלב שמתקין דפדפן, כלומר זה המצב **הרגיל** שם
    ולא תקלה — ובדיוק בגלל זה הוא צריך להיאמר, אחרת הוא נשכח.
    """
    reason = _browser_skip_reason(terminalreporter)
    if not reason:
        return
    terminalreporter.write_sep("-", "בדיקות דפדפן")
    terminalreporter.write_line(
        "כל בדיקות הדפדפן דולגו — הכיסוי שלהן בריצה הזאת הוא אפס."
    )
    terminalreporter.write_line(f"  הסיבה: {reason}")


class AdminLiveServer(NamedTuple):
    """מה ש-``admin_live_server`` מחזיר.

    ``profiler_hits`` הוא רשימת הנתיבים תחת ``/api/profiler/`` שבאמת הגיעו
    לשרת. טסט בידוד בודק שהיא ריקה — כלומר סופר בצד השרת במקום להסיק
    מהיעדר שגיאה בדפדפן, ששם כל כשל רשת נבלע ב-``catch`` של ה-JS.
    """

    base_url: str
    session_cookie: str
    profiler_hits: List[str]


@pytest.fixture(scope="module")
def admin_live_server():
    """מריץ את הוובאפ האמיתי עם session של אדמין, בלי לגעת ב-DB או ברשת חיצונית.

    מרים שרת ``loopback`` מקומי על ``127.0.0.1`` בפורט אקראי — זו הרשת
    היחידה שנוגעים בה, ובדיקת הבריאות פונה אליו דרך ``urllib``. אין חיבור
    למסד נתונים ואין יציאה החוצה.

    מחזיר ``AdminLiveServer(base_url, session_cookie, profiler_hits)``.

    ``MonkeyPatch.context`` ולא ``MonkeyPatch()`` ידני: הוא מבטל את עצמו
    ביציאה מהבלוק **גם כשההקמה נופלת באמצע**. עם ``patch.undo()`` שיושב רק
    אחרי ה-yield, חריגה בהקמה הייתה מותירה ``ADMIN_USER_IDS`` ו-``SECRET_KEY``
    דרוכים לכל שאר הסוויטה — כשל שמתגלה בטסט אחר לגמרי.
    """
    import threading
    import time
    import urllib.request

    import webapp.app as app_mod
    from werkzeug.serving import make_server

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ADMIN_USER_IDS", "1")

        app = app_mod.app
        patch.setitem(app.config, "SECRET_KEY", "browser-tests-admin-session")

        # ה-session נבנה דרך ``test_client``, לא דרך route עזר: Flask אוסר
        # ``@app.route`` אחרי הבקשה הראשונה, ובסוויטה מלאה טסט קודם כבר עשה זאת.
        with app.test_client() as client:
            with client.session_transaction() as sess:
                sess["user_id"] = 1
                sess["user_data"] = {"id": 1, "is_admin": True, "is_premium": False}
            cookie = client.get_cookie("session")
            assert cookie is not None, "לא נוצר session cookie"
            session_cookie = cookie.value

        # פורט 0: הליבה בוחרת פורט פנוי ומקצה אותו באותה פעולה. בחירת פורט
        # מראש ואז bind נפרד היא חלון מירוץ — מישהו אחר יכול לתפוס אותו בין
        # שתי הפעולות.
        # עטיפת WSGI שסופרת בקשות לפרופיילר שהגיעו לשרת האמיתי. היא כאן ולא
        # ב-``before_request`` של האפליקציה כדי לא לשנות קוד ייצור בשביל טסט.
        profiler_hits: List[str] = []

        def counting_app(environ, start_response):
            path = environ.get("PATH_INFO", "") or ""
            if path.startswith("/api/profiler/"):
                profiler_hits.append(path)
            return app(environ, start_response)

        httpd = make_server("127.0.0.1", 0, counting_app, threaded=True)
        port = httpd.server_port
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()

        try:
            for _ in range(60):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1)
                    break
                except Exception as exc:
                    if "HTTP Error" in str(exc):  # השרת עונה, גם אם 404
                        break
                    time.sleep(0.25)
            else:  # pragma: no cover
                pytest.skip("שרת הבדיקה לא עלה")

            yield AdminLiveServer(f"http://127.0.0.1:{port}", session_cookie, profiler_hits)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)
