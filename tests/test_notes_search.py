"""בדיקות לחיפוש הפתקים בוובאפ.

**שתי שכבות, ובכוונה.**

*הצורה* של הצינור נבדקת על מה ש**אתר הקריאה שולח בפועל** ל-``aggregate``,
ולא על ערך ההחזרה של פונקציית הבנייה. אפשר לכתוב בונה נכון לחלוטין ולשכוח
לחבר אליו את הראוט, והבדיקה הייתה ירוקה — הלקח מתועד ב-
``tests/test_files_pipelines_drop_heavy_fields_early.py``, שנכתב אחרי
שבדיוק זה קרה.

*ההתנהגות* נבדקת מול מפרש קטן של שלבי האגרגציה שהצינור הזה משתמש בהם.
המפרש מדמה את **מונגו**, לא את מה שנוח: ``$substrCP`` חותך בתווים,
``$substrBytes`` חותך בבייטים **וזורק** כשהגבול נוחת באמצע תו, ורג'קס
בתוך ``$in`` מתנהג כמו ``$regex``. בלי הנאמנות הזו הבדיקות לא היו מסוגלות
ליפול על הבאגים שהן קיימות בשבילם.
"""

import re

import pytest

flask = pytest.importorskip("flask")

from sticky_notes_target import NOTE_COLOR_ORDER, NOTE_SEARCH_PREVIEW_CHARS  # noqa: E402


# --------------------------------------------------------------------------
# מפרש אגרגציה מינימלי — נאמן למונגו, לא נוח לבדיקה
# --------------------------------------------------------------------------

class _MongoLikeError(Exception):
    """מה שמונגו זורקת כשגבול חיתוך בבייטים נוחת באמצע תו UTF-8."""


_MISSING = object()


def _get_path(doc, path):
    cur = doc
    for part in str(path).split("."):
        if not isinstance(cur, dict) or part not in cur:
            return _MISSING
        cur = cur[part]
    return cur


def _evaluate(expr, doc):
    """הערכת ביטוי אגרגציה. מכיר רק את האופרטורים שהצינור הזה שולח."""
    if isinstance(expr, str) and expr.startswith("$"):
        value = _get_path(doc, expr[1:])
        return value
    if not isinstance(expr, dict):
        return expr

    (op, arg), = expr.items()

    if op == "$ifNull":
        first = _evaluate(arg[0], doc)
        return _evaluate(arg[1], doc) if first is _MISSING or first is None else first
    if op == "$literal":
        return arg
    if op == "$gt":
        left, right = _evaluate(arg[0], doc), _evaluate(arg[1], doc)
        return left > right
    if op == "$regexMatch":
        source = _evaluate(arg["input"], doc)
        if source is _MISSING:
            # מונגו דורשת מחרוזת; שדה חסר הוא שגיאה ולא ``false``. זו הסיבה
            # ש-``$ifNull`` עוטף את ``title`` בצינור האמיתי.
            raise _MongoLikeError("$regexMatch needs a string input")
        flags = re.IGNORECASE if "i" in str(arg.get("options") or "") else 0
        return re.search(arg["regex"], str(source), flags) is not None
    if op == "$strLenCP":
        return len(str(_evaluate(arg, doc)))
    if op == "$strLenBytes":
        return len(str(_evaluate(arg, doc)).encode("utf-8"))
    if op == "$substrCP":
        source = str(_evaluate(arg[0], doc))
        start, count = int(arg[1]), int(arg[2])
        return source[start:start + count]
    if op == "$substrBytes":
        # **בכוונה מדויק.** ``$substrBytes`` על גבול שנוחת באמצע אות עברית
        # מחזיר ``Location28657``, ולא טקסט קצוץ — ולכן מוטציה שמחליפה את
        # ``$substrCP`` בו **חייבת** להיכשל ולא "רק להיראות אחרת".
        raw = str(_evaluate(arg[0], doc)).encode("utf-8")
        start, count = int(arg[1]), int(arg[2])
        chunk = raw[start:start + count]
        try:
            return chunk.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _MongoLikeError(
                "Location28657: index is in the middle of a UTF-8 character"
            ) from exc
    raise NotImplementedError(f"אופרטור שאינו נתמך במפרש: {op}")


def _value_matches(value, condition):
    if condition is None:
        # ``{field: null}`` במונגו תופס גם שדה חסר וגם ``null`` — וזו בדיוק הצורה של
        # ``active_notes_filter`` (``archived_at: None``). השוואה רגילה הייתה מסננת
        # כל פתק פעיל, שאין לו את השדה בכלל.
        return value is _MISSING or value is None
    if isinstance(condition, re.Pattern):
        return isinstance(value, str) and condition.search(value) is not None
    if not isinstance(condition, dict) or not any(k.startswith("$") for k in condition):
        return value == condition

    for op, operand in condition.items():
        if op == "$exists":
            if (value is not _MISSING) != bool(operand):
                return False
        elif op == "$regex":
            flags = re.IGNORECASE if "i" in str(condition.get("$options") or "") else 0
            if not isinstance(value, str) or re.search(operand, value, flags) is None:
                return False
        elif op == "$options":
            continue
        elif op == "$in":
            if not any(_value_matches(value, alt) for alt in operand):
                return False
        elif op == "$eq":
            if value != operand:
                return False
        else:
            raise NotImplementedError(f"אופרטור שאילתה שאינו נתמך: {op}")
    return True


def _doc_matches(doc, query):
    for key, condition in query.items():
        if key == "$or":
            if not any(_doc_matches(doc, branch) for branch in condition):
                return False
        elif key == "$and":
            if not all(_doc_matches(doc, branch) for branch in condition):
                return False
        else:
            if not _value_matches(_get_path(doc, key), condition):
                return False
    return True


def _run_pipeline(docs, pipeline):
    rows = [dict(d) for d in docs]
    for stage in pipeline:
        (name, spec), = stage.items()
        if name == "$match":
            rows = [d for d in rows if _doc_matches(d, spec)]
        elif name == "$addFields":
            for row in rows:
                for field, expr in spec.items():
                    row[field] = _evaluate(expr, row)
        elif name == "$project":
            rows = [_project(d, spec) for d in rows]
        elif name == "$sort":
            for field, direction in reversed(list(spec.items())):
                rows.sort(key=lambda d: _sort_key(d.get(field)), reverse=direction < 0)
        elif name == "$limit":
            rows = rows[:int(spec)]
        elif name == "$unset":
            drop = [spec] if isinstance(spec, str) else list(spec)
            rows = [{k: v for k, v in d.items() if k not in drop} for d in rows]
        else:
            raise NotImplementedError(f"שלב שאינו נתמך במפרש: {name}")
    return rows


def _project(doc, spec):
    """``$project`` כמו במונגו: הכללה **או** החרגה, ו-``_id`` היחיד שמותר לערבב.

    בהכללה ``_id`` נשאר אלא אם הוחרג במפורש, וכל שדה שלא נמנה יורד — כולל הגוף. ערבוב של
    הכללה והחרגה בשדה אחר הוא שגיאה במונגו (``Cannot do exclusion on field … in inclusion
    projection``), ולכן גם כאן.
    """
    others = {k: bool(v) for k, v in spec.items() if k != "_id"}
    if len(set(others.values())) > 1:
        raise _MongoLikeError("Cannot mix inclusion and exclusion in $project")
    if any(others.values()):
        keep = set(others) | ({"_id"} if spec.get("_id", 1) else set())
        return {k: v for k, v in doc.items() if k in keep}
    drop = set(others) | ({"_id"} if "_id" in spec and not spec["_id"] else set())
    return {k: v for k, v in doc.items() if k not in drop}


def _sort_key(value):
    """סדר ה-BSON במידה שהצינור נשען עליה: ``false`` לפני ``true``."""
    if isinstance(value, bool):
        return (1, int(value))
    if value is None:
        return (0, 0)
    return (2, value)


# --------------------------------------------------------------------------
# סטאבים והתקנה
# --------------------------------------------------------------------------

class _StubNotes:
    def __init__(self, docs):
        self.docs = [dict(d) for d in docs]
        #: **כל צינור שנשלח בפועל** — זו הדלת שהמשתמש עובר בה.
        self.pipelines = []

    def aggregate(self, pipeline):
        self.pipelines.append(pipeline)
        return iter(_run_pipeline(self.docs, pipeline))


class _StubThreads:
    """אוסף ``note_threads`` — **מחזיר שורות מוכנות, ואינו מריץ את הצינור.**

    הצינור של החיפוש בתגובות (``note_threads.comment_search_pipeline``) נשען על ``$let``,
    ``$filter``, ``$regexFind`` ו-``$group``, ומפרש שמחקה אותם כאן היה בודק את המפרש. הוא נבדק
    מול מונגו אמיתי ב-``tests/test_notes_search_threads_mongo.py``. כאן נבדק מה **הראוט** עושה
    עם התשובה: המזהים נכנסים לפילטר של הפתקים, והפגיעה בשרשור לשורת התוצאה. ``rows`` הם שורות
    בצורה שה-``$group`` שם מחזיר; ``error`` — חריגה שה-``aggregate`` זורק.
    """

    def __init__(self, rows=(), error=None):
        self.rows = [dict(r) for r in rows]
        self.error = error
        self.pipelines = []

    def aggregate(self, pipeline):
        self.pipelines.append(pipeline)
        if self.error is not None:
            raise self.error
        return iter([dict(r) for r in self.rows])


class _StubDB:
    def __init__(self, docs, threads=None):
        self.sticky_notes = _StubNotes(docs)
        self.note_threads = threads if threads is not None else _StubThreads()

    def __getitem__(self, name):
        # הראוט ניגש לאוסף השרשורים לפי שם (``db[nt.NOTE_THREADS_COLLECTION]``), כמו בשאר הוובאפ.
        if name == "note_threads":
            return self.note_threads
        raise KeyError(name)


USER = 7
OTHER_USER = 8

#: גוף עברי ארוך מ-200 **תווים** — כלומר מעל 400 בייטים.
LONG_HEBREW = "שורה של טקסט בעברית שנועדה להיות ארוכה מספיק כדי להיחתך. " * 8


def _note(**over):
    doc = {
        "_id": over.pop("_id", "a" * 24),
        "user_id": USER,
        "content": "תוכן",
        "color": "yellow",
        "board_id": "b1",
        "updated_at": 1,
    }
    doc.update(over)
    return doc


def _make_client(monkeypatch, docs, threads=None):
    from webapp import sticky_notes_api

    db = _StubDB(docs, threads)
    monkeypatch.setattr(sticky_notes_api, "get_db", lambda: db)
    monkeypatch.setattr(sticky_notes_api, "_ensure_indexes", lambda: None)

    app = flask.Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(sticky_notes_api.sticky_notes_bp)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = USER
    client.db = db
    return client


@pytest.fixture
def client(monkeypatch):
    return _make_client(monkeypatch, [])


def _search(client, **params):
    from urllib.parse import urlencode
    return client.get("/api/sticky-notes/search?" + urlencode(params))


# --------------------------------------------------------------------------
# דירוג
# --------------------------------------------------------------------------

def test_a_match_in_the_title_outranks_a_newer_match_in_the_body(monkeypatch):
    """כותרת מנצחת גוף — **גם כשהפתק השני עודכן אחריו**.

    זו כל ההחלטה על הדירוג. הפתק שהמילה בגוף שלו נבחר כאן כעדכני יותר
    בכוונה: בלי ``_title_hit`` במיון, ``updated_at`` לבדו היה מעלה אותו
    לראש — כלומר מוטציה שמסירה את שדה הדירוג **מסדרת מחדש** ואינה רק
    מאבדת שדה.

    נופלת אם ``_title_hit`` יוסר מה-``$sort``, או אם כיוונו יתהפך.
    """
    client = _make_client(monkeypatch, [
        _note(_id="title-hit", title="פתק על מיגרציה", content="לא רלוונטי", updated_at=1),
        _note(_id="body-hit", content="כאן כתובה המילה מיגרציה בגוף", updated_at=99),
    ])

    body = _search(client, q="מיגרציה").get_json()

    assert [r["id"] for r in body["results"]] == ["title-hit", "body-hit"]


def test_within_the_same_group_the_newest_note_is_first(monkeypatch):
    """ובתוך כל קבוצה — לפי עדכון אחרון.

    נופלת אם ``updated_at`` ייעלם מהמיון או שכיוונו יתהפך.
    """
    client = _make_client(monkeypatch, [
        _note(_id="old", content="מיגרציה", updated_at=1),
        _note(_id="new", content="מיגרציה", updated_at=99),
    ])

    body = _search(client, q="מיגרציה").get_json()

    assert [r["id"] for r in body["results"]] == ["new", "old"]


# --------------------------------------------------------------------------
# הגוף אינו יוצא, והוא יורד לפני המיון
# --------------------------------------------------------------------------

def test_the_note_body_never_leaves_the_database(monkeypatch):
    """התשובה נושאת תצוגה מקדימה, **ולעולם לא את הגוף**.

    שתי טענות, ושתיהן נחוצות: שהגוף נשאר בגבול המסד (ולא נשמט בסריאלייזר),
    ושהתוכן המלא אינו מופיע בשום מקום בתשובה.

    **ה-``$project`` בהכללה** — רשימה של מה שנשאר, בלי ``content`` — ולא ``{"content": 0}``
    שהיה כאן עד אוקטובר 2026: החרגה אחרי ``$addFields`` השאירה את הגוף בקלט של המיון
    (``mongodb.md`` דפוס 5; הנימוק בשלב 3 של ``build_note_search_pipeline``, והמדידה מול
    מונגו אמיתי ב-``tests/test_note_archive_mongo.py``).

    נופלת אם ``$project`` יוסר מהצינור, יחזור להחרגה, או יכלול את הגוף.
    """
    client = _make_client(monkeypatch, [_note(content=LONG_HEBREW)])

    resp = _search(client, q="שורה")
    body = resp.get_json()

    stages = [next(iter(s)) for s in client.db.sticky_notes.pipelines[0]]
    assert "$project" in stages
    projected = client.db.sticky_notes.pipelines[0][stages.index("$project")]["$project"]
    assert projected and all(v == 1 for v in projected.values()), projected
    assert "content" not in projected

    assert "content" not in body["results"][0]
    assert LONG_HEBREW not in resp.get_data(as_text=True)


def test_the_body_is_dropped_before_the_sort(monkeypatch):
    """סדר השלבים: ``$project`` **לפני** ``$sort``.

    בסדר ההפוך מונגו החזירה בפרודקשן 292
    (``QueryExceededMemoryLimitNoDiskUseAllowed``) והקוד נפל למסלול איטי;
    ``allowDiskUse`` אינו מציל כי Atlas מתעלם ממנו ב-Flex. הבדיקה כאן היא
    על **הסדר**, ולא רק על הנוכחות, כי צינור שמכיל את שני השלבים בסדר הלא
    נכון עובר כל בדיקת נוכחות.

    נופלת אם ה-``$project`` יוזז אחרי המיון.
    """
    client = _make_client(monkeypatch, [_note()])
    _search(client, q="תוכן")

    stages = [next(iter(s)) for s in client.db.sticky_notes.pipelines[0]]
    assert stages.index("$project") < stages.index("$sort")


# --------------------------------------------------------------------------
# עברית: תווים, לא בייטים
# --------------------------------------------------------------------------

def test_the_preview_is_cut_in_characters_not_bytes(monkeypatch):
    """‏200 **תווים**, גם כשכל אות היא שני בייטים.

    זה ``amir-bug-patterns`` H6, והאירוע קרה בריפו הזה: אינדקס שנספר
    בתווים נכנס לאופרטור שמודד בבייטים, מונגו זרקה, והמשתמש קיבל "לא
    נמצאו תוצאות" על חיפוש שמעולם לא רץ.

    נופלת אם ``$substrCP`` יוחלף ב-``$substrBytes`` — המפרש זורק בדיוק
    כמו מונגו — וגם אם התקרה עצמה תשתנה.
    """
    client = _make_client(monkeypatch, [_note(content=LONG_HEBREW)])

    hit = _search(client, q="שורה").get_json()["results"][0]

    assert len(hit["preview"]) == NOTE_SEARCH_PREVIEW_CHARS
    assert hit["preview"] == LONG_HEBREW[:NOTE_SEARCH_PREVIEW_CHARS]
    assert hit["preview_truncated"] is True


def test_a_note_that_fits_in_characters_but_not_in_bytes_is_not_truncated(monkeypatch):
    """הגודל נמדד ב**תווים**, וזה נבדק בדיוק במרווח שבו שתי היחידות חלוקות.

    **המרווח הזה הוא כל הבדיקה.** פתק קצר סתם היה עובר גם על מדידה
    בבייטים — הגרסה הראשונה של הבדיקה הזו נכתבה כך, ומוטציה שהחליפה
    ``$strLenCP`` ב-``$strLenBytes`` **עברה אותה**. אות עברית היא שני
    בייטים, ולכן פתק של 150 תווים תופס 270 בייטים: הוא נכנס בתקרה של 200
    תווים ואינו נכנס בתקרה של 200 בייטים. רק שם ההבדל נראה.

    נופלת אם ``$strLenCP`` יוחלף ב-``$strLenBytes``, ואם ההשוואה תהפוך
    ל-``$gte``.
    """
    fits = "מילה " * 30
    assert len(fits) <= NOTE_SEARCH_PREVIEW_CHARS < len(fits.encode("utf-8")), (
        "התנאי המקדים: הפתק חייב לשבת **בין** שתי היחידות, אחרת הבדיקה "
        "אינה מסוגלת ליפול"
    )
    client = _make_client(monkeypatch, [_note(content=fits)])

    hit = _search(client, q="מילה").get_json()["results"][0]

    assert hit["preview"] == fits
    assert hit["preview_truncated"] is False


# --------------------------------------------------------------------------
# בעלות
# --------------------------------------------------------------------------

def test_another_users_note_is_never_returned(monkeypatch):
    """הפתק של מישהו אחר אינו חוזר — גם כשהמילה בו בדיוק.

    נופלת אם ``user_id`` יוסר מה-``$match``, או אם הוא יילקח מפרמטר
    בבקשה במקום מהסשן.
    """
    client = _make_client(monkeypatch, [
        _note(_id="mine", content="סוד משותף"),
        _note(_id="theirs", user_id=OTHER_USER, content="סוד משותף"),
    ])

    body = _search(client, q="סוד").get_json()

    assert [r["id"] for r in body["results"]] == ["mine"]
    assert client.db.sticky_notes.pipelines[0][0]["$match"]["user_id"] == USER


def test_a_user_id_in_the_query_string_is_ignored(monkeypatch):
    """ואי אפשר להחליף משתמש דרך ה-URL.

    נופלת אם מישהו יקרא ``request.args`` במקום ``session``.
    """
    client = _make_client(monkeypatch, [_note(_id="theirs", user_id=OTHER_USER, content="סוד")])

    body = _search(client, q="סוד", user_id=OTHER_USER).get_json()

    assert body["results"] == []


# --------------------------------------------------------------------------
# סינון צבע
# --------------------------------------------------------------------------

@pytest.mark.parametrize("stored", [
    "yellow", "#ffffcc", "#FFFFCC", "#FfFfCc", "#ffc", "#FFC", "#ffffccff", "#ffcf",
])
def test_the_colour_filter_catches_every_spelling(monkeypatch, stored):
    """כל צורת כתיבה של הצהוב — אותה תוצאה.

    **זה לא תיאורטי.** במסד היום 176 פתקים שמורים כ-``#FFFFCC`` באותיות
    גדולות, בעוד שהפלטה מחזיקה ``#ffffcc`` — כלומר סינון שמשווה למזהה
    בלבד היה מחזיר אפס, בלי שגיאה ובלי סימן.

    נופלת אם ה-``$in`` יוחלף בשוויון, ואם הרג'קס יאבד את הדגל ``i``.
    """
    client = _make_client(monkeypatch, [_note(content="מיגרציה", color=stored)])

    body = _search(client, q="מיגרציה", color="yellow").get_json()

    assert len(body["results"]) == 1, f"{stored!r} לא נתפס"


def test_the_colour_filter_does_not_catch_a_different_shade(monkeypatch):
    """ושני הצהובים נשארים נפרדים.

    ``#ffffba`` אינו צורת כתיבה של ``#ffffcc`` אלא צבע אחר בפלטה. רג'קס
    רחב מדי היה מאחד אותם ומחזיר תשובה שגויה דווקא כשהמסנן עובד.

    נופלת אם הרג'קס יאבד את העיגון או יתרחב.
    """
    client = _make_client(monkeypatch, [
        _note(_id="canonical", content="מיגרציה", color="#FFFFCC"),
        _note(_id="other", content="מיגרציה", color="#ffffba"),
    ])

    body = _search(client, q="מיגרציה", color="yellow").get_json()

    assert [r["id"] for r in body["results"]] == ["canonical"]


def test_the_colour_filter_is_an_and_not_an_or(monkeypatch):
    """הצבע מצטמצם, ואינו מוסיף.

    אילו הצבע היה נכנס כענף ב-``$or`` של המחטים, כל פתק צהוב היה חוזר גם
    בלי המילה. נופלת בדיוק על זה.
    """
    client = _make_client(monkeypatch, [
        _note(_id="word-and-colour", content="מיגרציה", color="yellow"),
        _note(_id="colour-only", content="משהו אחר לגמרי", color="yellow"),
    ])

    body = _search(client, q="מיגרציה", color="yellow").get_json()

    assert [r["id"] for r in body["results"]] == ["word-and-colour"]


def test_an_unknown_colour_is_refused_with_the_list_of_valid_ids(monkeypatch):
    """צבע שאינו בפלטה נדחה, **ורשימת החוקיים בתשובה**.

    מסנן שנשלח ולא הוחל הוא תשובה לשאלה אחרת. אותה הכרעה כבר מקודדת
    ב-``mcp_server/handlers`` עבור כתיבה.

    נופלת אם הערך יישמט בשקט, או אם הרשימה תיעלם מהתשובה.
    """
    client = _make_client(monkeypatch, [_note(content="מיגרציה")])

    resp = _search(client, q="מיגרציה", color="turquoise")

    assert resp.status_code == 400
    body = resp.get_json()
    assert body["error"] == "invalid_color"
    assert body["allowed"] == list(NOTE_COLOR_ORDER)
    assert client.db.sticky_notes.pipelines == [], "שאילתה לא הייתה אמורה לרוץ"


# --------------------------------------------------------------------------
# המחט עצמה
# --------------------------------------------------------------------------

@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_an_empty_query_is_refused_and_does_not_become_everything(monkeypatch, raw):
    """מחט ריקה אינה "הכול".

    רג'קס ריק תופס כל פתק, ומחט של רווחים תופסת כל פתק שיש בו רווח —
    כלומר תשובה לשאלה שלא נשאלה. ``_sanitize_text`` מסירה תווי בקרה ולא
    רווחים, ולכן ה-``.strip()`` בראוט הוא מה שמפריד בין השניים.

    נופלת אם ה-``.strip()`` יוסר, או אם הבדיקה תוחלף ב"שלח בכל מקרה".
    """
    client = _make_client(monkeypatch, [_note()])

    resp = _search(client, q=raw)

    assert resp.status_code == 400
    assert resp.get_json()["error"] == "empty_query"
    assert client.db.sticky_notes.pipelines == [], "שאילתה לא הייתה אמורה לרוץ"


@pytest.mark.parametrize("needle,stored,expected", [
    ("config.py", "ראו config.py", 1),
    ("config.py", "ראו configXpy", 0),
    ("a(", "הביטוי a( נשבר", 1),
])
def test_regex_metacharacters_in_the_query_are_literal(monkeypatch, needle, stored, expected):
    """מה שהמשתמש הקליד הוא טקסט, לא דפוס.

    בלי ``re.escape``, ``config.py`` היה תופס גם ``configXpy``, ו-``a(``
    היה מפיל את מונגו בשגיאת פרסור.

    נופלת אם ``re.escape`` יוסר מהפילטר או מ-``$regexMatch``.
    """
    client = _make_client(monkeypatch, [_note(content=stored)])

    body = _search(client, q=needle).get_json()

    assert len(body["results"]) == expected


def test_a_note_without_a_title_is_found_and_does_not_break_the_ranking(monkeypatch):
    """פתק בלי שם — הרוב במסד — נמצא, ואינו מפיל את הדירוג.

    ``title`` אינו קיים כשדה ברוב המסמכים, ו-``$regexMatch`` על שדה חסר
    זורק במונגו במקום להחזיר ``false``. ``$ifNull`` הוא מה שמונע את זה.

    נופלת אם ה-``$ifNull`` סביב ``$title`` יוסר — המפרש זורק בדיוק כמו
    מונגו.
    """
    client = _make_client(monkeypatch, [_note(_id="untitled", content="מילה בגוף בלבד")])

    resp = _search(client, q="מילה")

    assert resp.status_code == 200
    body = resp.get_json()
    assert [r["id"] for r in body["results"]] == ["untitled"]
    assert body["results"][0]["title"] == ""


# --------------------------------------------------------------------------
# תקרות
# --------------------------------------------------------------------------

def test_the_limit_is_capped_however_large_the_request(monkeypatch):
    """‏``limit`` מגיע מה-URL, ולכן הוא נחסם.

    בלי תקרה בקשה אחת גוררת את כל מכסת המשתמש לתוך המיון ולתוך התשובה.

    נופלת אם החסם העליון יוסר.
    """
    from webapp import sticky_notes_api

    client = _make_client(monkeypatch, [_note()])
    _search(client, q="תוכן", limit=100000)

    stages = {next(iter(s)): s for s in client.db.sticky_notes.pipelines[0]}
    assert stages["$limit"]["$limit"] == sticky_notes_api.NOTE_SEARCH_MAX_LIMIT + 1


@pytest.mark.parametrize("raw", ["abc", "0", "-5", ""])
def test_a_nonsense_limit_falls_back_and_does_not_fail_the_request(monkeypatch, raw):
    """‏``?limit=abc`` הוא ברירת מחדל, לא 500.

    נופלת אם ה-``int()`` יישאר חשוף, או אם הערכים הלא חוקיים יעברו.
    """
    from webapp import sticky_notes_api

    client = _make_client(monkeypatch, [_note()])
    resp = _search(client, q="תוכן", limit=raw)

    assert resp.status_code == 200
    stages = {next(iter(s)): s for s in client.db.sticky_notes.pipelines[0]}
    assert stages["$limit"]["$limit"] == sticky_notes_api.NOTE_SEARCH_DEFAULT_LIMIT + 1


def test_the_sentinel_row_reports_truncation_and_is_not_returned(monkeypatch):
    """שורת הסנטינל היא **ראיה** שיש עוד, ואינה נספרת בתשובה.

    ``limit + 1`` נשלח, והשורה הנוספת נחתכת בפייתון. ספירה ששווה לתקרה
    היא ניחוש; שורה שחזרה היא עובדה.

    נופלת אם ה-``+ 1`` יוסר, או אם השורה הנוספת תדלוף לתשובה.
    """
    docs = [_note(_id=f"n{i}", content="מיגרציה", updated_at=i) for i in range(5)]
    client = _make_client(monkeypatch, docs)

    body = _search(client, q="מיגרציה", limit=3).get_json()

    assert body["truncated"] is True
    assert body["count"] == 3
    assert len(body["results"]) == 3


def test_no_truncation_flag_when_everything_fits(monkeypatch):
    """וכשהכול נכנס — אין "יש עוד".

    נופלת אם ``truncated`` ייגזר מהשוואה לתקרה במקום מהשורה הנוספת.
    """
    docs = [_note(_id=f"n{i}", content="מיגרציה", updated_at=i) for i in range(3)]
    client = _make_client(monkeypatch, docs)

    body = _search(client, q="מיגרציה", limit=3).get_json()

    assert body["truncated"] is False
    assert body["count"] == 3


# --------------------------------------------------------------------------
# זהות התוצאה
# --------------------------------------------------------------------------

def test_the_result_links_through_the_single_permalink_builder(monkeypatch):
    """הקישור הוא ``/note/<id>`` ואינו מורכב משדות היעד.

    ``boards_ui.note_permalink`` הוא הבונה היחיד, והוא מכיר את שלושת
    הסוגים. צרכן שמרכיב URL בעצמו הוא בדיוק מה שהפונקציה ההיא נכתבה כדי
    לבטל — ופתק לוח, שאין לו ``file_id``, היה נוחת בשורש האתר.

    נופלת אם מישהו יחזור לבנות ``/md/<file_id>`` כאן.
    """
    client = _make_client(monkeypatch, [
        _note(_id="b" * 24, content="מיגרציה", board_id="brd"),
    ])

    hit = _search(client, q="מיגרציה").get_json()["results"][0]

    assert hit["url"] == "/note/" + "b" * 24
    assert hit["target"] == "board"


def test_a_legacy_colour_is_reported_as_itself_and_not_as_a_palette_id(monkeypatch):
    """צבע שאינו בפלטה מוצג כמות שהוא, ו-``color_id`` ריק.

    נופלת אם ``note_color_id`` יתחיל להמציא מזהה לגוון שאינו בפלטה.
    """
    client = _make_client(monkeypatch, [_note(content="מיגרציה", color="#AABBCC")])

    hit = _search(client, q="מיגרציה").get_json()["results"][0]

    assert hit["color"] == "#aabbcc"
    assert hit["color_id"] == ""


# --------------------------------------------------------------------------
# הארכיון — מוסתר, אלא אם ביקשו
# --------------------------------------------------------------------------

def _archived_note(**over):
    """פתק בארכיון בצורה שההעברה כותבת: ``archived_at`` ובלי שדות יעד אחרים."""
    import datetime as _dt

    doc = _note(**over)
    doc.pop("board_id", None)
    doc["archived_at"] = _dt.datetime(2026, 10, 25, tzinfo=_dt.timezone.utc)
    return doc


def test_an_archived_note_is_left_out_unless_asked(monkeypatch):
    """בלי הפרמטר — רק הפתק הפעיל. עם ``include_archived=1`` — גם פתק הארכיון, עם ``target``
    ``archive`` (התווית "ארכיון" בעמוד). והתשובה מחזירה את מה שהוחל."""
    live, gone = "a" * 24, "b" * 24
    client = _make_client(monkeypatch, [_note(_id=live, content="רעיון"),
                                        _archived_note(_id=gone, content="רעיון")])

    hidden = _search(client, q="רעיון").get_json()
    assert [h["id"] for h in hidden["results"]] == [live]
    assert hidden["include_archived"] is False

    shown = _search(client, q="רעיון", include_archived="1").get_json()
    assert {h["id"]: h["target"] for h in shown["results"]} == {live: "board", gone: "archive"}
    assert shown["include_archived"] is True


@pytest.mark.parametrize("raw", ["0", ""])
def test_zero_or_nothing_leaves_the_archive_out(monkeypatch, raw):
    client = _make_client(monkeypatch, [_archived_note(content="רעיון")])
    body = _search(client, q="רעיון", include_archived=raw).get_json()
    assert body["ok"] is True and body["results"] == [] and body["include_archived"] is False


@pytest.mark.parametrize("raw", ["true", "false", "yes", "2", "on"])
def test_any_other_include_archived_value_is_refused(monkeypatch, raw):
    """``bool()`` על המחרוזת היה הופך ``"false"`` לאמת. סירוב, עם הערכים התקינים — כמו
    ``invalid_color``, ולא התעלמות שמחזירה ``ok`` על מסנן שלא הוחל."""
    client = _make_client(monkeypatch, [_archived_note(content="רעיון")])
    resp = _search(client, q="רעיון", include_archived=raw)
    assert resp.status_code == 400
    assert resp.get_json() == {"ok": False, "error": "invalid_include_archived", "allowed": ["0", "1"]}
    assert client.db.sticky_notes.pipelines == [], "שום שאילתה לא נשלחה"


@pytest.mark.parametrize("where", [
    {"file_id": "f1", "file_name": "notes.md", "scope_id": "s1"},
    {"board_id": "b9"},
    {"repo_name": "CodeBot", "repo_path": "webapp/app.py"},
    "archive",
], ids=["file", "board", "repo", "archive"])
def test_the_projection_keeps_everything_the_hit_is_built_from(monkeypatch, where):
    """ה-``$project`` מונה את מה שנשאר. שדה ש-``_as_search_hit`` או ``note_target_ref`` קוראים
    ושלא נמנה היה יורד בשקט — פתק קובץ בלי ``file_name``, או כל פתק כ-``unknown``. לכן הפגיעה
    מהצינור משווה לפגיעה שנבנית מ**המסמך המלא**, לכל סוג יעד."""
    import datetime as _dt

    from webapp.sticky_notes_api import _as_search_hit

    # צבע שאינו ברירת המחדל ותאריך אמיתי — שדה שירד היה נראה אחרת בפגיעה, ולא זהה במקרה.
    shown = {"title": "שם", "color": "blue_light",
             "updated_at": _dt.datetime(2026, 10, 20, tzinfo=_dt.timezone.utc)}
    if where == "archive":
        doc = _archived_note(**shown)
    else:
        doc = _note(**shown, **where)
        if "board_id" not in where:
            doc.pop("board_id")
    client = _make_client(monkeypatch, [doc])

    [hit] = _search(client, q="שם", include_archived="1").get_json()["results"]
    expected = _as_search_hit({**doc, "preview": doc["content"], "preview_truncated": False})
    assert hit == expected


# --------------------------------------------------------------------------
# תגובות בשרשורים — הראוט מול מה ש-``note_threads.search_comments`` מחזיר
# --------------------------------------------------------------------------
#
# הצינור של החיפוש בתגובות עצמו נבדק מול מונגו אמיתי (``tests/test_notes_search_threads_mongo.py``).
# כאן אוסף השרשורים מחזיר שורות מוכנות בצורה של ה-``$group`` שם, והפתקים נושאים ``ObjectId`` —
# כמו במסד — כי המזהים שנמצאו נכנסים לפילטר כ-``ObjectId``.

def _oid(n):
    from bson import ObjectId

    return ObjectId(f"6a8cfe7e35f97a799c4436{n:02d}")


def _thread_row(note_oid, *, thread=1, status="open", snippet="קטע מהתגובה", cut_start=False, cut_end=True):
    # ``top`` — ה-``output`` של ``$top`` בצינור: מזהה השרשור, הסטטוס, הקטע ושני דגלי החיתוך.
    return {"_id": str(note_oid), "top": [str(_oid(50 + thread)), status, snippet, cut_start, cut_end]}


def test_a_note_found_only_in_a_comment_says_so_and_links_to_its_thread(monkeypatch):
    """הפתק נמצא אף שהמילה אינה בשם ובגוף שלו, עם ``thread_match`` — מזהה השרשור, הסטטוס והקטע — ו-
    ``body_match: false``, שמכבה בעמוד את הרמז "המילה מופיעה בהמשך הפתק". הקישור נושא את השרשור,
    כדי שהפתק ייפתח עם השרשור פתוח. נופל בלי החיפוש בתגובות, או בלי הענף בפילטר."""
    found, other = _oid(1), _oid(2)
    threads = _StubThreads([_thread_row(found, snippet="…הוחלט על מיגרציה…")])
    client = _make_client(monkeypatch, [_note(_id=found, content="בלי המילה"),
                                        _note(_id=other, content="גם כאן בלי")], threads)

    [hit] = _search(client, q="מיגרציה").get_json()["results"]

    assert hit["id"] == str(found)
    assert hit["body_match"] is False
    assert hit["thread_match"] == {"thread_id": str(_oid(51)), "status": "open", "snippet": "…הוחלט על מיגרציה…",
                                   "snippet_cut_start": False, "snippet_cut_end": True}
    assert hit["url"] == f"/note/{found}?thread={_oid(51)}"


def test_a_note_found_in_the_body_and_in_a_comment_appears_once_with_both(monkeypatch):
    """פתק אחד, תוצאה אחת: התצוגה המקדימה של הגוף כרגיל, ו-``thread_match`` לצידה."""
    both = _oid(3)
    threads = _StubThreads([_thread_row(both, status="resolved")])
    client = _make_client(monkeypatch, [_note(_id=both, content="מיגרציה בגוף")], threads)

    [hit] = _search(client, q="מיגרציה").get_json()["results"]

    assert hit["body_match"] is True and hit["preview"] == "מיגרציה בגוף"
    assert hit["thread_match"]["status"] == "resolved"


def test_a_note_found_by_its_title_alone_is_not_a_body_match(monkeypatch):
    """``body_match`` הוא "הגוף תאם", ולא "הפתק נמצא": פגיעת שם בלבד אינה מדליקה את הרמז. עם עוגן:
    פתק שהגוף שלו תאם מקבל ``true`` באותה בדיקה."""
    client = _make_client(monkeypatch, [_note(_id="a" * 24, title="מיגרציה", content="בלי"),
                                        _note(_id="b" * 24, content="מיגרציה בגוף")])

    hits = {h["id"]: h for h in _search(client, q="מיגרציה").get_json()["results"]}

    assert hits["a" * 24]["body_match"] is False
    assert hits["b" * 24]["body_match"] is True
    assert hits["a" * 24]["thread_match"] is None and hits["a" * 24]["url"] == "/note/" + "a" * 24


def test_a_comment_hit_obeys_the_colour_filter(monkeypatch):
    """הצבע הוא תנאי מעל המחטים, ולכן גם פתק שנמצא בתגובה צריך להיות בצבע שנבחר. עוגן: פתק בצבע
    שנבחר שנמצא באותה דרך כן חוזר."""
    blue, yellow = _oid(4), _oid(5)
    threads = _StubThreads([_thread_row(blue), _thread_row(yellow, thread=2)])
    client = _make_client(monkeypatch, [_note(_id=blue, content="x", color="blue_light"),
                                        _note(_id=yellow, content="x", color="yellow")], threads)

    body = _search(client, q="מיגרציה", color="blue_light").get_json()

    assert [h["id"] for h in body["results"]] == [str(blue)]


def test_a_comment_hit_on_an_archived_note_needs_include_archived(monkeypatch):
    """הכרעת המשתמש: תגובות בפתק שבארכיון נמצאות רק עם "כלול ארכיון", כמו הפתק עצמו."""
    live, gone = _oid(6), _oid(7)
    threads = _StubThreads([_thread_row(live), _thread_row(gone, thread=2)])
    client = _make_client(monkeypatch, [_note(_id=live, content="x"), _archived_note(_id=gone, content="x")], threads)

    assert [h["id"] for h in _search(client, q="מיגרציה").get_json()["results"]] == [str(live)]
    shown = _search(client, q="מיגרציה", include_archived="1").get_json()["results"]
    assert {h["id"] for h in shown} == {str(live), str(gone)}


def test_the_threads_are_searched_for_the_session_user_with_the_content_needle(monkeypatch):
    """החיפוש בתגובות תחום למשתמש מה-session — ``user_id`` בכתובת אינו משנה דבר — ומקבל את מחט
    התוכן: מה שהוקלד אחרי ``strip`` בלבד, כמו הגוף."""
    threads = _StubThreads()
    client = _make_client(monkeypatch, [], threads)

    _search(client, q="  שתי  מילים  ", user_id=str(OTHER_USER))

    [pipeline] = threads.pipelines
    first = pipeline[0]["$match"]
    assert first["user_id"] == USER
    assert first["comments.body"] == {"$regex": re.escape("שתי  מילים"), "$options": "i"}


def test_without_a_comment_hit_the_notes_pipeline_is_the_one_sent_before(monkeypatch):
    """כשאף תגובה לא תאמה, ה-``$match`` שנשלח לפתקים **זהה** לזה שבלי הענף — אותה צורה, ואותה
    רשומה במטמון התוכניות. ועם פגיעה — הענף נכנס לאותו ``$or``."""
    from sticky_notes_target import note_search_filter

    client = _make_client(monkeypatch, [_note(content="x")])
    _search(client, q="מיגרציה")
    [pipeline] = client.db.sticky_notes.pipelines
    assert pipeline[0]["$match"] == note_search_filter(
        USER, "מיגרציה", search_content=True, content_needle="מיגרציה")

    hit = _oid(8)
    client = _make_client(monkeypatch, [_note(_id=hit, content="x")], _StubThreads([_thread_row(hit)]))
    _search(client, q="מיגרציה")
    [pipeline] = client.db.sticky_notes.pipelines
    assert pipeline[0]["$match"]["$or"][-1] == {"_id": {"$in": [hit]}}


def test_a_database_failure_in_the_threads_search_still_answers_and_says_so(monkeypatch):
    """הכרעת המשתמש: כשל של המסד בחיפוש בתגובות אינו מפיל את החיפוש. הפתקים חוזרים לפי השם והגוף,
    ו-``threads_unavailable`` אומר לעמוד שהתגובות לא נבדקו. בלי הסימון, פתק שנמצא רק בתגובה היה
    נעלם בלי שום סימן (``silent-fallback-to-worse-path``)."""
    from pymongo.errors import OperationFailure

    client = _make_client(monkeypatch, [_note(content="מיגרציה בגוף")],
                          _StubThreads(error=OperationFailure("boom")))

    resp = _search(client, q="מיגרציה")

    assert resp.status_code == 200
    body = resp.get_json()
    assert body["threads_unavailable"] is True
    assert [h["body_match"] for h in body["results"]] == [True]


def test_when_the_threads_answer_there_is_no_unavailable_flag(monkeypatch):
    """המצב התקין: בלי ``threads_unavailable`` בכלל — כמו ברשימות הפתקים."""
    client = _make_client(monkeypatch, [_note(content="מיגרציה")])
    assert "threads_unavailable" not in _search(client, q="מיגרציה").get_json()


def test_a_bug_in_the_threads_search_is_not_labelled_unavailable(monkeypatch):
    """R10: רק ``PyMongoError`` הוא "התגובות לא נבדקו". באג — כאן ``TypeError`` — עולה ל-``except``
    של הראוט ועונה 500, ולא מקבל את התווית של תקלה צפויה."""
    client = _make_client(monkeypatch, [_note(content="מיגרציה")], _StubThreads(error=TypeError("bug")))

    resp = _search(client, q="מיגרציה")

    assert resp.status_code == 500
    assert "threads_unavailable" not in resp.get_json()
