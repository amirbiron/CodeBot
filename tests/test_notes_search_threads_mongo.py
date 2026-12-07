"""חיפוש בפתקים שמוצא גם תגובות בשרשורים — מול **מונגו אמיתי**, בשני הצרכנים.

**למה מסד אמיתי.** לב החיפוש בתגובות (``note_threads.comment_search_pipeline``) נשען על ``$let``,
``$filter``, ``$regexFind``, ``$substrCP`` ו-``$group``, וכל מה שחשוב בו הוא התנהגות של המסד: באיזו
יחידה ``idx`` נמדד, מה ``$regexMatch`` עושה עם "התגובה נמחקה" (תגובה בלי ``body``), והאם ההתאמה
בלי רישיות של ``$regexFind`` היא זו של ``$regex``. דמות שכתובה ביד הייתה עונה לפי מה שכותב הדמות
חושב. ובאותה מידה — ההצלבה עם אוסף הפתקים (ארכיון, צבע, שרשור יתום, תקרה) והתוכנית שמונגו בוחרת
כשהפילטר מקבל ענף נוסף, שנמדדת כאן בפרופיילר ובתוכנית, על השאילתות **שהקוד שולח**.

**מדלגים רק על "אין שרת"** (``_note_threads_harness.mongo_reachable``): כתובת שגויה או אימות שנכשל
מפילים, כי הם תקלת תצורה ולא היעדר שירות.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("pymongo")
flask = pytest.importorskip("flask")

from bson import ObjectId  # noqa: E402
from bson.codec_options import CodecOptions, DatetimeConversion  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _mongo_profiler import profiled  # noqa: E402
from _note_threads_harness import insert_board, insert_note, mongo_reachable, temp_database  # noqa: E402

import note_threads as nt  # noqa: E402

USER, OTHER = 7, 8
WORD = "מיגרציה"


@pytest.fixture(scope="module", autouse=True)
def _mongo_server():
    """"אין שרת" נבדק פעם אחת למודול, **בהקמה ולא באיסוף** (``claude-md-snippets/testing.md`` §7):
    ב-``pytestmark`` הבדיקה הייתה פונה לרשת בכל איסוף של הקובץ, גם בהרצה שלא בוחרת אותו. מה נחשב
    "אין שרת" — ``mongo_reachable``, המשותף לכל קובצי המונגו כאן."""
    if not mongo_reachable():
        pytest.skip("דורש MONGODB_URL עם שרת מונגו נגיש")


#: גבולות של אינדקס על תאריך כוללים את התאריך המרבי של BSON — בלי ``DATETIME_AUTO`` הפענוח של
#: תשובת ה-explain זורק ``InvalidBSON`` (כמו ב-``tests/test_note_archive_mongo.py``).
_EXPLAIN_CODEC = CodecOptions(datetime_conversion=DatetimeConversion.DATETIME_AUTO, tz_aware=True)


@pytest.fixture
def db():
    with temp_database("codebot_search_threads_it_") as database:
        # האינדקסים של השרשורים מוצהרים בעלייה (``DatabaseManager._create_indexes``), ולא כאן — ולכן
        # הם נבנים במסד הזמני מאותו מפרט, כדי שהתוכנית שנמדדת תהיה זו של הייצור.
        for spec in nt.note_threads_indexes():
            database[nt.NOTE_THREADS_COLLECTION].create_index(spec["keys"], name=spec["name"])
        yield database


class _RecordingDb:
    """המסד האמיתי, וכל ``aggregate`` על הפתקים ועל השרשורים נרשם — **הצינור שהראוט שלח**."""

    def __init__(self, real: Any) -> None:
        self._real = real
        self.aggregates: dict[str, list] = {"sticky_notes": [], nt.NOTE_THREADS_COLLECTION: []}

    def _wrap(self, name: str) -> Any:
        real, sent = self._real[name], self.aggregates.setdefault(name, [])

        class _Coll:
            def __getattr__(self, attr: str) -> Any:
                return getattr(real, attr)

            def aggregate(self, pipeline: Any, *args: Any, **kwargs: Any) -> Any:
                sent.append(pipeline)
                return real.aggregate(pipeline, *args, **kwargs)

        return _Coll()

    def __getattr__(self, name: str) -> Any:
        if name in ("sticky_notes", nt.NOTE_THREADS_COLLECTION):
            return self._wrap(name)
        return getattr(self._real, name)

    def __getitem__(self, name: str) -> Any:
        if name in ("sticky_notes", nt.NOTE_THREADS_COLLECTION):
            return self._wrap(name)
        return self._real[name]


@pytest.fixture
def api(db, monkeypatch):
    """הבלופרינט האמיתי מול המסד הזמני, עם ``_ensure_indexes`` האמיתי."""
    from webapp import sticky_notes_api

    recording = _RecordingDb(db)
    monkeypatch.setattr(sticky_notes_api, "get_db", lambda: recording)
    sticky_notes_api._ensure_indexes()
    assert sticky_notes_api._INDEX_READY, "הבנייה של _ensure_indexes לא הושלמה מול מסד הבדיקה"

    app = flask.Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(sticky_notes_api.sticky_notes_bp)

    def search(user_id: int = USER, **params: Any) -> dict:
        from urllib.parse import urlencode

        client = app.test_client()
        with client.session_transaction() as sess:
            sess["user_id"] = user_id
        resp = client.get("/api/sticky-notes/search?" + urlencode(params))
        assert resp.status_code == 200, resp.get_json()
        return resp.get_json()

    return SimpleNamespace(module=sticky_notes_api, search=search, recording=recording)


@pytest.fixture
def mcp(db):
    from mcp_server.backend import ProductionBackend

    backend = ProductionBackend(mongo_db=db)

    def search(*, is_admin: bool = False, user_id: int = USER, **kwargs: Any) -> dict:
        query = kwargs.pop("query", WORD)
        if kwargs.get("search_content"):
            kwargs.setdefault("content_query", query)
        out = backend.search_notes(user_id, query=query, limit=kwargs.pop("limit", 20), is_admin=is_admin, **kwargs)
        assert out["ok"] is True, out
        return out

    return search


def comment(db, note_id: str, body: str, *, user_id: int = USER) -> str:
    """שרשור חדש על הפתק, דרך הכותב היחיד לאוסף — ומזהה השרשור."""
    res = nt.create_thread(db[nt.NOTE_THREADS_COLLECTION], user_id=user_id, note_id=note_id,
                           author=nt.user_author(), body=body)
    assert res["ok"] is True, res
    return str(res["thread_id"])


def board_note(db, *, user_id: int = USER, **kw: Any) -> str:
    return insert_note(db, user_id, board_id=insert_board(db, user_id), **kw)


def web_hits(res: dict) -> dict:
    return {hit["id"]: hit for hit in res["results"]}


def mcp_hits(res: dict) -> dict:
    return {hit["id"]: hit for hit in res["notes"]}


# == נמצא בתגובה ===============================================================================


def test_a_word_only_in_a_comment_finds_the_note_in_the_page_and_in_the_agent(api, mcp, db):
    """תגובה שיש בה מילה שאין בגוף הפתק: הפתק נמצא, מסומן "שרשור", עם קטע מהתגובה, והקישור נושא
    את השרשור. בעמוד — ``body_match: false``, שמכבה את הרמז. עוגן: פתק שהמילה בגוף שלו נמצא באותה
    שאילתה עם ``body_match: true``."""
    in_comment = board_note(db, content="גוף בלי המילה", minutes=1)
    thread = comment(db, in_comment, f"הוחלט: {WORD} ביום שני")
    in_body = board_note(db, content=f"{WORD} בגוף", minutes=2)

    page = web_hits(api.search(q=WORD))
    assert set(page) == {in_comment, in_body}
    assert page[in_comment]["body_match"] is False and page[in_body]["body_match"] is True
    match = page[in_comment]["thread_match"]
    assert match["thread_id"] == thread and match["status"] == "open" and WORD in match["snippet"]
    assert page[in_comment]["url"] == f"/note/{in_comment}?thread={thread}"
    assert page[in_body]["thread_match"] is None

    agent = mcp_hits(mcp(search_content=True))
    assert set(agent) == {in_comment, in_body}
    assert agent[in_comment]["thread_match"]["thread_id"] == thread
    assert WORD in agent[in_comment]["thread_match"]["snippet"]


def test_in_the_agent_the_comments_go_with_the_body_and_only_with_it(mcp, db):
    """בלי ``search_content`` התגובה אינה נמצאת, ואותו חיפוש עם הדגל מוצא אותה. עוגן: פתק שהמילה בשם
    שלו נמצא בחיפוש לפי שם, כך ש"לא נמצא" אינו חיפוש שבור."""
    in_comment = board_note(db, content="גוף בלי")
    comment(db, in_comment, f"תגובה עם {WORD}")
    titled = board_note(db, title=WORD, content="בלי")

    by_title = mcp()
    assert set(mcp_hits(by_title)) == {titled} and by_title["searched_threads"] is False

    with_body = mcp(search_content=True)
    assert in_comment in mcp_hits(with_body) and with_body["searched_threads"] is True


def test_a_word_in_the_body_and_in_a_comment_gives_one_hit_with_both(api, mcp, db):
    both = board_note(db, content=f"{WORD} בגוף")
    comment(db, both, f"וגם {WORD} בתגובה")

    page = api.search(q=WORD)
    assert [h["id"] for h in page["results"]] == [both]
    [hit] = page["results"]
    assert hit["body_match"] is True and hit["preview"] == f"{WORD} בגוף" and WORD in hit["thread_match"]["snippet"]

    assert [h["id"] for h in mcp(search_content=True)["notes"]] == [both]


def test_a_comment_in_a_resolved_thread_is_found_and_marked_resolved(api, mcp, db):
    """החלטה נרשמת הרבה פעמים דווקא בשרשור שנסגר — ולכן הוא נכלל, עם הסטטוס."""
    note = board_note(db, content="בלי")
    thread = comment(db, note, f"סיכום: {WORD}")
    res = nt.resolve_thread(db[nt.NOTE_THREADS_COLLECTION], user_id=USER, note_id=note, thread_id=thread,
                            author=nt.user_author())
    assert res["ok"] is True, res

    assert web_hits(api.search(q=WORD))[note]["thread_match"]["status"] == "resolved"
    assert mcp_hits(mcp(search_content=True))[note]["thread_match"]["status"] == "resolved"


def test_the_newest_matching_comment_represents_the_note(api, db):
    """הכרעת המשתמש: כמה תגובות תואמות באותו פתק — הנציג הוא התגובה התואמת החדשה ביותר, מכל
    השרשורים, והקישור פותח את השרשור שלה. תגובה חדשה יותר שאינה תואמת אינה משנה את הבחירה."""
    note = board_note(db, content="בלי")
    coll = db[nt.NOTE_THREADS_COLLECTION]
    t0 = datetime(2026, 11, 1, tzinfo=timezone.utc)
    old = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body=f"ישן {WORD}", now=t0)
    new = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="בלי המילה",
                           now=t0 + timedelta(hours=1))
    nt.add_comment(coll, user_id=USER, note_id=note, thread_id=new["thread_id"], author=nt.user_author(),
                   body=f"חדש {WORD}", now=t0 + timedelta(hours=2))
    nt.add_comment(coll, user_id=USER, note_id=note, thread_id=old["thread_id"], author=nt.user_author(),
                   body="תגובה אחרונה בלי", now=t0 + timedelta(hours=3))

    match = web_hits(api.search(q=WORD))[note]["thread_match"]
    assert match["thread_id"] == str(new["thread_id"]) and match["snippet"] == f"חדש {WORD}"


def test_inside_a_thread_the_newest_match_wins_even_when_it_was_pushed_first(api, db):
    """שני כותבים עם שעונים נפרדים: תגובה שנדחפה למערך **אחרי** אחרת יכולה לשאת ``created_at``
    מוקדם ממנה. הנציג הוא החדשה לפי הזמן, ולא האחרונה במערך. נופל על ``$last``."""
    note = board_note(db, content="בלי")
    coll = db[nt.NOTE_THREADS_COLLECTION]
    t0 = datetime(2026, 11, 1, tzinfo=timezone.utc)
    created = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(),
                               body=f"חדשה בזמן {WORD}", now=t0 + timedelta(hours=2))
    nt.add_comment(coll, user_id=USER, note_id=note, thread_id=created["thread_id"], author=nt.user_author(),
                   body=f"שעון מפגר {WORD}", now=t0 + timedelta(hours=1))

    assert web_hits(api.search(q=WORD))[note]["thread_match"]["snippet"] == f"חדשה בזמן {WORD}"


# == מה שחל על כל פגיעה — גם על פגיעה בתגובה ==================================================


def test_a_comment_on_an_archived_note_needs_include_archived(api, mcp, db):
    """עוגן: תגובה בפתק פעיל נמצאת באותה שאילתה."""
    live = board_note(db, content="בלי")
    comment(db, live, f"פעיל {WORD}")
    gone = insert_note(db, USER, content="בלי", archived_at=datetime(2026, 10, 25, tzinfo=timezone.utc))
    comment(db, gone, f"בארכיון {WORD}")

    assert set(web_hits(api.search(q=WORD))) == {live}
    assert set(web_hits(api.search(q=WORD, include_archived="1"))) == {live, gone}
    assert set(mcp_hits(mcp(search_content=True))) == {live}
    assert set(mcp_hits(mcp(search_content=True, include_archived=True))) == {live, gone}


def test_a_comment_hit_obeys_the_colour_filter(api, db):
    blue = board_note(db, content="בלי", color="blue_light")
    yellow = board_note(db, content="בלי", color="yellow")
    for note in (blue, yellow):
        comment(db, note, f"תגובה {WORD}")

    assert set(web_hits(api.search(q=WORD, color="blue_light"))) == {blue}


# == הרשאות ===================================================================================


def test_a_comment_by_another_user_is_never_found_and_never_shown(api, mcp, db):
    """התגובות תחומות ל-``user_id``. גם שרשור של משתמש אחר שנרשם על מזהה של **הפתק שלי** — אין בו
    שום דבר שלי — אינו מכניס את הפתק לתוצאה, וגם לא את הקטע ממנו. עוגן: תגובה שלי באותה שאילתה
    נמצאת. נופל אם הסינון ``user_id`` יושמט מהחיפוש בתגובות."""
    mine = board_note(db, content="בלי")
    comment(db, mine, f"שלי {WORD}")
    target = board_note(db, content="בלי")
    comment(db, target, f"סוד-של-אחר {WORD}", user_id=OTHER)
    theirs = board_note(db, user_id=OTHER, content="בלי")
    comment(db, theirs, f"סוד-של-אחר {WORD}", user_id=OTHER)

    for res in (api.search(q=WORD), mcp(search_content=True), mcp(search_content=True, is_admin=True)):
        hits = web_hits(res) if "results" in res else mcp_hits(res)
        assert set(hits) == {mine}, res
        assert "סוד-של-אחר" not in json.dumps(res, ensure_ascii=False)


def test_a_repo_note_comment_reaches_only_an_admin_through_the_agent(mcp, db):
    """קטע מתגובה הוא תוכן, ולכן ב-MCP הוא יוצא רק על פתק ש-``codekeeper_get_note`` היה מחזיר — פתק
    ריפו לאדמין בלבד. עוגן: תגובה על פתק לוח נמצאת לאותו קורא. נופל אם השער יושמט."""
    repo = insert_note(db, USER, content="בלי", repo_name="CodeBot", repo_path="app.py")
    comment(db, repo, f"ריפו-סודי {WORD}")
    board = board_note(db, content="בלי")
    comment(db, board, f"לוח {WORD}")

    reader = mcp(search_content=True)
    assert set(mcp_hits(reader)) == {board}
    assert "ריפו-סודי" not in json.dumps(reader, ensure_ascii=False)

    admin = mcp_hits(mcp(search_content=True, is_admin=True))
    assert set(admin) == {board, repo} and "ריפו-סודי" in admin[repo]["thread_match"]["snippet"]


# == מלכודות ==================================================================================


def test_a_deleted_comment_does_not_break_the_search(api, mcp, db):
    """"התגובה נמחקה" נשארת במערך בלי ``body``, גם כשנכתבת אחריה תגובה חדשה. החיפוש אינו נופל, והתגובה
    החיה באותו שרשור נמצאת. נופל אם ההגנה על גוף חסר תוסר מהצינור."""
    coll = db[nt.NOTE_THREADS_COLLECTION]
    note = board_note(db, content="בלי")
    created = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="תגובה ראשונה")
    deleted = nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=created["thread_id"],
                                comment_id=created["comment_id"])
    assert deleted["ok"] is True and deleted["removed"] is False, deleted  # "התגובה נמחקה" ולא ירידה
    nt.add_comment(coll, user_id=USER, note_id=note, thread_id=created["thread_id"], author=nt.user_author(),
                   body=f"חיה {WORD}")
    assert any(nt.is_deleted_comment(c) for c in coll.find_one({"note_id": note})["comments"])

    page = api.search(q=WORD)
    assert "threads_unavailable" not in page and set(web_hits(page)) == {note}
    agent = mcp(search_content=True)
    assert agent["searched_threads"] is True and set(mcp_hits(agent)) == {note}


def test_orphans_and_repeated_comments_do_not_take_places_in_the_cap(api, mcp, db):
    """התקרה ושורת הסנטינל נספרות על פתקים, אחרי ההצלבה עם אוסף הפתקים: שרשור יתום (הפתק נמחק)
    וכמה תגובות באותו פתק אינם תופסים מקום, ולכן ``truncated`` אומר אמת."""
    many = board_note(db, content="בלי", minutes=2)
    for i in range(3):
        comment(db, many, f"תגובה {i} {WORD}")
    one = board_note(db, content="בלי", minutes=1)
    comment(db, one, f"יחידה {WORD}")
    comment(db, str(ObjectId()), f"יתום {WORD}")  # אין פתק כזה

    full = api.search(q=WORD, limit="2")
    assert full["count"] == 2 and full["truncated"] is False
    cut = api.search(q=WORD, limit="1")
    assert cut["count"] == 1 and cut["truncated"] is True

    assert mcp(search_content=True, limit=2)["truncated"] is False
    assert mcp(search_content=True, limit=1)["truncated"] is True


@pytest.mark.parametrize(("body", "needle", "cut_start", "cut_end"), [
    ("א" * 1000 + f" {WORD} " + "ב" * 2990, WORD, True, True),       # עברית, באמצע תגובה של 4,000
    ("🙂" * 300 + "Deploy" + "🙂" * 300, "deploy", True, True),         # אימוג'י, ורישיות שונה
    (f"{WORD} בהתחלה", WORD, False, False),                            # תגובה קצרה — כולה
    ("a" * 500 + "ש" * 190 + "c" * 500, "ש" * 190, True, True),          # התאמה ארוכה — ההקשר מתקצר
], ids=["hebrew", "emoji-and-case", "short", "long-match"])
def test_the_snippet_holds_the_match_and_is_cut_in_characters(api, db, body, needle, cut_start, cut_end):
    """הקטע, מול מונגו אמיתי: ``idx`` של ``$regexFind`` הוא אינדקס תווים, החיתוך ``$substrCP``, וההתאמה
    בלי רישיות — אותה התאמה שבחרה את התגובה. המילה (או ההתאמה כולה) **בתוך** הקטע, הקטע באורך
    ``COMMENT_SNIPPET_CHARS`` תווים לכל היותר, והדגלים אומרים אם נחתך בכל צד. ``len`` של פייתון
    סופר נקודות קוד, כמו ``$strLenCP`` — ולכן אימוג'י אחד הוא תו אחד בשני הצדדים."""
    note = board_note(db, content="בלי")
    comment(db, note, body)

    match = web_hits(api.search(q=needle))[note]["thread_match"]

    assert needle.lower() in match["snippet"].lower()
    assert match["snippet"] in body
    assert len(match["snippet"]) <= nt.COMMENT_SNIPPET_CHARS
    assert (match["snippet_cut_start"], match["snippet_cut_end"]) == (cut_start, cut_end)
    if not cut_start and not cut_end:
        assert match["snippet"] == body


# == הצינור כפי שנשלח, והתוכנית =================================================================


def _values_of(node: Any, key: str) -> list:
    if isinstance(node, dict):
        return [v for k, v in node.items() if k == key] + [x for v in node.values() for x in _values_of(v, key)]
    if isinstance(node, list):
        return [x for v in node for x in _values_of(v, key)]
    return []


def test_the_threads_search_reads_by_the_user_index_and_sorts_nothing(api, db):
    """על **הצינור שהראוט שלח** ל-``note_threads``: התוכנית נשענת על אינדקס שמתחיל ב-``user_id`` ולא
    על סריקה של כל האוסף, **ואין בה מיון חוסם** — הנציג של כל פתק נבחר ב-``$top`` בתוך הקיבוץ, ולא
    ב-``$sort`` של כל השרשורים התואמים בהיסטוריה של המשתמש (שגיאה 292, ותקרת המיון בזיכרון של Flex).
    והקיבוץ לא נשפך לדיסק. שישים שרשורים עם תגובה של 4,000 תווים בעברית, ושלושים של משתמש אחר."""
    body = ("ח" * 1990 + f" {WORD} " + "ט" * 2000)[: nt.MAX_COMMENT_CHARS]
    for _ in range(60):
        comment(db, board_note(db, content="בלי"), body)
    for _ in range(30):  # שרשורים של משתמש אחר — האינדקס אמור לדלג עליהם
        comment(db, board_note(db, user_id=OTHER, content="בלי"), body, user_id=OTHER)

    res = api.search(q=WORD, limit="100")
    assert res["count"] == 60

    [pipeline] = api.recording.aggregates[nt.NOTE_THREADS_COLLECTION]
    explain = db.command(
        "explain", {"aggregate": nt.NOTE_THREADS_COLLECTION, "pipeline": pipeline, "cursor": {}},
        verbosity="executionStats", codec_options=_EXPLAIN_CODEC,
    )
    stages = _values_of(explain, "stage")
    assert "COLLSCAN" not in stages, stages
    assert any(name in (nt.NOTE_THREADS_BY_NOTE_INDEX, nt.NOTE_THREADS_PENDING_INDEX)
               for name in _values_of(explain, "indexName")), stages
    assert not any("SORT" in str(stage) for stage in stages), stages
    assert not any(_values_of(explain, "usedDisk")), "הקיבוץ נשפך לדיסק"


def _seed_words_with_comments(db) -> None:
    """אותו תרחיש של ``tests/test_note_archive_mongo.py`` (מילה נדירה ואחריה מילה נפוצה), ועכשיו גם
    עם תגובות: לשלושים פתקים יש תגובה עם שתי המילים, ולכן השאילתה של הפתקים נשלחת **עם** הענף של
    המזהים — בשתי המילים — והתוכנית שנמדדת היא זו שהענף יכול היה לשנות."""
    now = datetime.now(timezone.utc)
    docs = [{"user_id": USER, "board_id": "b", "updated_at": now - timedelta(minutes=i),
             "content": ("מילה נדירה " if i % 50 == 0 else "תוכן רגיל ") * 20} for i in range(1000)]
    docs += [{"user_id": USER, "content": "ארכיון " * 20, "archived_at": now - timedelta(seconds=i),
              "updated_at": now - timedelta(minutes=2000 + i)} for i in range(300)]
    ids = db.sticky_notes.insert_many(docs).inserted_ids
    for oid in ids[5:1000:33][:30]:
        comment(db, str(oid), "תגובה עם המילה נדירה ועם תוכן")


def test_with_comment_hits_a_common_word_after_a_rare_one_still_stops_at_the_cap(mcp, db):
    """**מטמון התוכניות, עם הענף החדש.** היום החיפוש של ה-MCP קורא לפי ``user_archived_updated_idx`` ונעצר
    בתקרה; ענף ``_id`` ב-``$or`` יכול לשנות את התוכנית שמונגו בוחרת. נמדד בפרופיילר של המסד הזמני על
    השאילתות שבאמת רצו: מילה נדירה ואחריה מילה נפוצה, ומספר המסמכים שנקראים במילה הנפוצה לא קופץ.
    ``is_admin=True`` — בלי הקריאה של שער פתק הריפו, כדי שהפרופיילר ימדוד רק את שאילתת החיפוש."""
    from webapp.sticky_notes_api import _QUERY_INDEX_SPECS

    _seed_words_with_comments(db)
    mcp(query="חימום", is_admin=True)  # בונה את האינדקסים לפני המדידה

    with profiled(db) as entries:
        for word in ("נדירה", "נדירה", "תוכן", "תוכן"):
            out = mcp(query=word, search_content=True, is_admin=True)
            assert out["count"] == 20 and out["searched_threads"] is True
    # הפרופיילר רושם לפי סדר הריצה; רק שאילתות ה-``find`` על הפתקים — לא ה-``aggregate`` על השרשורים.
    runs = [e for e in entries if e.get("op") == "query" and e.get("ns") == f"{db.name}.sticky_notes"]

    assert len(runs) == 4, runs
    assert all("$or" in run["command"]["filter"] and any("_id" in b for b in run["command"]["filter"]["$or"])
               for run in runs), "הענף של המזהים לא נשלח — הבדיקה אינה מודדת את מה שהיא מתיימרת"
    for run in runs[2:]:
        assert run["docsExamined"] <= 50, run  # 21 נדרשים (תקרה ושורת סנטינל)
    keys = dict(_QUERY_INDEX_SPECS)["user_archived_updated_idx"]
    expected_scan = "IXSCAN { " + ", ".join(f"{field}: {order}" for field, order in keys) + " }"
    assert all(run["planSummary"] == expected_scan for run in runs[2:]), runs
