"""טסטים ל-handlers של הפתקים הדביקים ב-MCP (list/create/update).

הכול הרמטי: fake backend שמקליט kwargs, בלי Flask ובלי Mongo. את נכונות
ה-scope בודקים מול make_scope_id האמיתי (sticky_notes_scope בשורש — מודול טהור).
"""

from mcp_server import handlers
from mcp_server.backend import _as_note, _EnforcedIndex, _notes_scope_filter
from mcp_server.handlers import (
    DEFAULT_NOTE_COLOR,
    MAX_NOTE_CONTENT,
    NOTE_FLOATING_ANCHOR,
    _note_content_error,
)


class _NotesBackend:
    """Fake שמקליט את הקריאה האחרונה ומחזיר תשובת הצלחה קבועה."""

    def __init__(self):
        self.calls = []

    def list_notes(self, user_id, *, file_name, include_content=True):
        # הדמה הורחבה ולא עוקפה: ``include_content`` נרשם בצד, כך שצורת
        # הטאפל שהטסטים הישנים בודקים לא זזה.
        self.calls.append(("list", user_id, file_name))
        self.include_content = include_content
        return {"ok": True, "file_name": file_name, "count": 0, "notes": []}

    def create_note(self, user_id, *, file_name, content, line, color, anchor_text, anchor_id):
        self.calls.append(
            (
                "create",
                user_id,
                {
                    "file_name": file_name,
                    "content": content,
                    "line": line,
                    "color": color,
                    "anchor_text": anchor_text,
                    "anchor_id": anchor_id,
                },
            )
        )
        return {"ok": True, "note": {"id": "a" * 24, "content": content}}

    def update_note(self, user_id, *, note_id, fields):
        self.calls.append(("update", user_id, note_id, dict(fields)))
        return {"ok": True, "note": {"id": note_id, **fields}}

    @property
    def last_kwargs(self):
        return self.calls[-1][2]


# -- גוף הפתק: בלי ניקוי ----------------------------------------------------
#
# הגוף נשמר כמו שנשלח, אותו כלל של קבצים (``docs/quality/code-normalization.md``).
# עד אוקטובר 2026 ``_sanitize_note_text`` הריצה עליו ``html.unescape``, קיפול CRLF
# ומחיקת תווי בקרה, וה-handlers הוסיפו ``.strip()``.

#: גופים שכל אחת מהשכבות ההן הייתה משנה: ישויות בטקסט, בקוד בשורה ובבלוק קוד, URL
#: עם שם legacy בלי נקודה-פסיק (``&copy`` הפך ל-``©``), CRLF, תו בקרה, ורווחים בקצוות.
AS_SENT = (
    "&amp; &lt;div&gt; &quot;",
    "`&amp; &lt;div&gt; &quot;`",
    "```\n&amp; &lt;div&gt; &quot;\n```",
    "https://x.test/?a=1&copy=2&params=3",
    "line one\r\nline two\r\n",
    "bell\x07 between words",
    "  edge whitespace kept  \n",
)


def test_a_body_that_has_text_is_not_refused():
    for body in AS_SENT:
        assert _note_content_error(body) is None, repr(body)


def test_emptiness_is_judged_on_a_stripped_copy():
    """הסייג: פתק שכולו רווחים נדחה, גם בלי ``.strip()`` על מה שנשמר."""
    for body in ("", " ", "\n\t \r\n"):
        assert _note_content_error(body) == {"ok": False, "error": "empty_content"}, repr(body)


def test_a_body_that_is_not_a_string_is_invalid_content():
    """FastMCP דוחה את זה לפני ה-handler; זו הרשת לקורא ישיר, עם הקוד של הוובאפ."""
    for body in (None, 123, {"a": 1}, ["x"]):
        assert _note_content_error(body) == {"ok": False, "error": "invalid_content"}, body


def test_the_length_is_measured_on_what_is_stored():
    """רווחים בקצוות נספרים: הם חלק ממה שנשמר."""
    body = " " + "x" * (MAX_NOTE_CONTENT - 1)
    assert _note_content_error(body) is None
    assert _note_content_error(body + " ") == {
        "ok": False, "error": "content_too_long", "max": MAX_NOTE_CONTENT,
    }


# -- list_notes -------------------------------------------------------------


def test_list_notes_requires_file_name():
    be = _NotesBackend()
    assert handlers.list_notes(be, 7, file_name="  ") == {
        "ok": False,
        "error": "missing_file_name",
    }
    assert be.calls == []


def test_list_notes_strips_name_and_delegates():
    be = _NotesBackend()
    out = handlers.list_notes(be, 7, file_name=" notes.md ")
    assert out["ok"] is True
    assert be.calls[0] == ("list", 7, "notes.md")


# -- create_note ------------------------------------------------------------


def test_create_note_rejects_empty_and_whitespace_only_content():
    be = _NotesBackend()
    for body in ("", "  ", "\n\t \r\n"):
        assert handlers.create_note(be, 7, file_name="a.md", content=body)["error"] == "empty_content"
    assert be.calls == []


def test_create_note_keeps_a_body_of_control_characters():
    """ריקנות נבדקת על עותק אחרי ``strip``, שמסיר רק מה ש-``str.isspace`` מחשיב לרווח.

    U+0001 ו-U+0002 אינם כאלה, ולכן הגוף נשמר כמו שנשלח. תווי הבקרה של ASCII
    ש-``isspace`` כן מחשיב לרווח הם U+0009 עד U+000D (ובהם ``\\t``, ``\\n`` ו-``\\r``) ו-U+001C עד
    U+001F, וגוף שכולו מהם נדחה.

    עד אוקטובר 2026 הניקוי מחק אותם, והגוף הזה נדחה כ-``empty_content``.
    """
    be = _NotesBackend()
    handlers.create_note(be, 7, file_name="a.md", content="\x01\x02")
    assert be.last_kwargs["content"] == "\x01\x02"


def test_create_note_rejects_oversize_content():
    be = _NotesBackend()
    out = handlers.create_note(be, 7, file_name="a.md", content="x" * (MAX_NOTE_CONTENT + 1))
    assert out == {"ok": False, "error": "content_too_long", "max": MAX_NOTE_CONTENT}
    assert be.calls == []


def test_create_note_passes_the_body_exactly_as_sent():
    """עד אוקטובר 2026 ``a\\r\\nb&quot;c`` הגיע ל-backend כ-``a\\nb"c``."""
    for body in AS_SENT + ("a\r\nb&quot;c",):
        be = _NotesBackend()
        handlers.create_note(be, 7, file_name="a.md", content=body)
        assert be.last_kwargs["content"] == body, repr(body)


def test_create_note_invalid_line_rejected():
    be = _NotesBackend()
    for bad in (0, -3, "x", 10**7):
        out = handlers.create_note(be, 7, file_name="a.md", content="hi", line=bad)
        assert out["error"] == "invalid_line", bad
    assert be.calls == []


def test_create_note_without_line_sets_floating_sentinel():
    be = _NotesBackend()
    handlers.create_note(be, 7, file_name="a.md", content="hi")
    assert be.last_kwargs["anchor_id"] == NOTE_FLOATING_ANCHOR
    assert be.last_kwargs["line"] is None


def test_create_note_with_line_sets_no_sentinel():
    be = _NotesBackend()
    handlers.create_note(be, 7, file_name="a.md", content="hi", line=42)
    assert be.last_kwargs["anchor_id"] is None
    assert be.last_kwargs["line"] == 42


def test_create_note_color_default_and_fallback():
    be = _NotesBackend()
    handlers.create_note(be, 7, file_name="a.md", content="hi")
    assert be.last_kwargs["color"] == DEFAULT_NOTE_COLOR
    handlers.create_note(be, 7, file_name="a.md", content="hi", color="red")
    assert be.last_kwargs["color"] == DEFAULT_NOTE_COLOR  # לא-חוקי ⇒ ברירת מחדל
    handlers.create_note(be, 7, file_name="a.md", content="hi", color="#AABBCC")
    # ``hex`` שאינו בפלטה נשאר ``hex`` — אבל **מנורמל**. עד לפלטה הוא נשמר
    # ברישיות שבה הוקלד, וזה מה שייצר את אותו צבע בשתי צורות כתיבה במסד.
    assert be.last_kwargs["color"] == "#aabbcc"


def test_create_note_color_accepts_palette_id_and_folds_hex_into_it():
    """הקלט סובלני — מזהה **או** ``hex``; האחסון קנוני.

    זה החוזה שסוכן דרך ה-MCP רואה: הוא רשאי להמשיך לשלוח ``hex`` כפי
    שעשה תמיד, ו-``hex`` שתואם גוון של הפלטה מתקפל למזהה שלה במקום
    להיכתב כערך שביעי שאי אפשר לסנן לפיו.
    """
    be = _NotesBackend()

    handlers.create_note(be, 7, file_name="a.md", content="hi", color="pink_light")
    assert be.last_kwargs["color"] == "pink_light", "מזהה מהפלטה נשמר כמות שהוא"

    handlers.create_note(be, 7, file_name="a.md", content="hi", color="#FFDBDF")
    assert be.last_kwargs["color"] == "pink_light", "hex של הפלטה מתקפל למזהה"

    handlers.create_note(be, 7, file_name="a.md", content="hi", color="#FFFFCC")
    assert be.last_kwargs["color"] == "yellow", (
        "הצהוב הקיים הוא צבע בפלטה בזכות עצמו — ולא גוון של ``yellow_light``"
    )

    handlers.create_note(be, 7, file_name="a.md", content="hi", color="#ffc")
    assert be.last_kwargs["color"] == "yellow", "קיצור ``#rgb`` מתפרש כמו בדפדפן"


def test_an_unusable_colour_is_rejected_on_create_with_the_valid_ids():
    """**סוכן שמקבל ``ok`` על צבע שלא הוחל מדווח למשתמש דבר לא נכון.**

    עד כאן ערך לא תקין הוחלף בברירת המחדל, והתשובה הייתה ``ok`` — כלומר
    הסוכן אמר "צבעתי בכחול" על פתק צהוב. ערוץ הכשל היה קיים ואיש לא קרא
    בו, וזה בדיוק האישור השקרי של ``CRITICAL-PATTERNS`` K11.

    השגיאה נושאת את **רשימת המזהים התקינים**, כדי שהסוכן יתקן בניסיון
    הבא במקום לנחש. שלושת מסלולי היצירה נבדקים, כי הוולידציה משוכפלת
    בשלושתם ואין דרך אחרת לדעת שאחד מהם לא נשכח.

    נופלת אם תחזור הנפילה השקטה לברירת המחדל.
    """
    from sticky_notes_target import NOTE_COLOR_ORDER

    expected = {"ok": False, "error": "invalid_color", "allowed": list(NOTE_COLOR_ORDER)}

    be = _NotesBackend()
    assert handlers.create_note(be, 7, file_name="a.md", content="hi", color="blue") == expected
    assert be.calls == [], "שום פתק לא נוצר"

    b = _BoardsBackend()
    assert _h.create_board_note(b, 7, board_id=_VALID_BOARD, content="hi", color="nope") == expected
    assert b.calls == []

    r = _RepoNotesBackend()
    assert handlers.create_repo_note(
        r, 7, repo_name="CodeBot", repo_path="a.py", content="hi", color="#GGGGGG",
    ) == expected
    assert r.calls == []


def test_an_unusable_colour_is_rejected_on_update_and_nothing_is_written():
    """ובעדכון — **הצבע הקיים לא משתנה, וגם לא שום שדה אחר באותה קריאה.**

    השמטה שקטה הייתה משאירה את הפתק בצבעו הישן ומחזירה ``ok``: הסוכן היה
    מדווח על שינוי שלא קרה. והעצירה היא של העדכון **כולו** ולא של הצבע
    בלבד, אחרת קריאה אחת הייתה נכתבת למחצה — התוכן מתעדכן והצבע לא.

    נופלת אם תחזור ההתעלמות השקטה.
    """
    from sticky_notes_target import NOTE_COLOR_ORDER

    expected = {"ok": False, "error": "invalid_color", "allowed": list(NOTE_COLOR_ORDER)}
    be = _NotesBackend()

    assert handlers.update_note(be, 7, note_id="a" * 24, color="not-a-colour") == expected
    assert be.calls == [], "שום כתיבה לא יצאה לדרך"

    # גם לצד שדה תקין: העדכון נעצר, והתוכן **אינו** נכתב לבדו.
    assert handlers.update_note(
        be, 7, note_id="a" * 24, content="טקסט", color="not-a-colour",
    ) == expected
    assert be.calls == [], "הקריאה לא נכתבה למחצה"

    # ובקריאה תקינה — עובר כרגיל, כדי שהבדיקה לא תעבור רק כי הכל נחסם.
    handlers.update_note(be, 7, note_id="a" * 24, color="green_light")
    kind, _user, _nid, fields = be.calls[-1]
    assert kind == "update" and fields["color"] == "green_light"


def test_not_asking_for_a_colour_is_not_an_error():
    """**"לא ביקשתי צבע" אינו "ביקשתי צבע שאינו קיים".**

    ההבחנה היא כל מה שמפריד בין ולידציה מועילה לבין ולידציה שמעצבנת:
    ``None`` ומחרוזת ריקה אינם בקשה שנכשלה, ולכן ביצירה הם נופלים
    לברירת המחדל וב עדכון הם משאירים את הצבע הקיים — בשקט, ובצדק.

    נופלת אם הוולידציה תתחיל לדחות גם היעדר.
    """
    be = _NotesBackend()
    for empty in (None, "", "   "):
        handlers.create_note(be, 7, file_name="a.md", content="hi", color=empty)
        assert be.last_kwargs["color"] == DEFAULT_NOTE_COLOR, repr(empty)

    before = len(be.calls)
    assert handlers.update_note(be, 7, note_id="a" * 24, color="  ") == {
        "ok": False, "error": "no_fields_to_update",
    }
    assert len(be.calls) == before, "ולא נכתב דבר"


def test_create_note_anchor_text_trimmed_and_capped():
    be = _NotesBackend()
    handlers.create_note(be, 7, file_name="a.md", content="hi", anchor_text=" " + "t" * 300)
    assert be.last_kwargs["anchor_text"] == "t" * 256
    handlers.create_note(be, 7, file_name="a.md", content="hi", anchor_text="   ")
    assert be.last_kwargs["anchor_text"] is None


# -- update_note ------------------------------------------------------------


def test_update_note_rejects_bad_note_id():
    be = _NotesBackend()
    for bad in ("", "zzz", "a" * 23, "g" * 24):
        out = handlers.update_note(be, 7, note_id=bad, content="x")
        assert out == {"ok": False, "error": "invalid_note_id"}, bad
    assert be.calls == []


def test_update_note_requires_some_field():
    be = _NotesBackend()
    out = handlers.update_note(be, 7, note_id="a" * 24)
    assert out == {"ok": False, "error": "no_fields_to_update"}
    # **צבע לא-חוקי מדווח על עצמו**, ולא מתחפש ל"אין מה לעדכן". הניסוח
    # הישן היה מטעה בפני עצמו: הסוכן שלח שדה, הוא נדחה, והתשובה אמרה לו
    # שלא שלח כלום — כלומר הסתירה את הסיבה שהוא צריך כדי לתקן.
    from sticky_notes_target import NOTE_COLOR_ORDER

    out = handlers.update_note(be, 7, note_id="a" * 24, color="red")
    assert out == {"ok": False, "error": "invalid_color", "allowed": list(NOTE_COLOR_ORDER)}
    assert be.calls == []


def test_update_note_line_clears_anchor_fields():
    be = _NotesBackend()
    handlers.update_note(be, 7, note_id="a" * 24, line=7)
    assert be.calls[0][3] == {"line_start": 7, "anchor_id": None, "line_end": None}


def test_update_note_partial_fields_forwarded():
    be = _NotesBackend()
    handlers.update_note(be, 7, note_id="b" * 24, content="new", is_minimized=1)
    fields = be.calls[0][3]
    assert fields == {"content": "new", "is_minimized": True}  # רק מה שנמסר, bool אמיתי


def test_update_note_passes_the_name_as_sent_and_leaves_the_rule_to_the_backend():
    """השם עובר ל-backend כמו שנשלח. הנירמול ו"ריק ← מחיקה" הם ``title_update_fields``, שה-backend מריץ
    — אותה פונקציה של שני מסלולי העדכון בוובאפ. כאן ה-backend מדומה ורק מתעד את ``fields``; מה שנשמר
    נבדק מעל ``ProductionBackend`` (``tests/test_mcp_note_rename.py``) ומול מונגו אמיתי
    (``tests/test_mcp_note_rename_mongo.py``)."""
    be = _NotesBackend()
    handlers.update_note(be, 7, note_id="a" * 24, title="  שם   חדש\n ")
    assert be.calls[0][3] == {"title": "  שם   חדש\n "}


def test_update_note_an_empty_name_alone_is_an_update_and_not_no_fields():
    """שם ריק, או רווחים בלבד, הוא בקשה למחוק את השם — ולכן עדכון, ולא ``no_fields_to_update``."""
    for empty in ("", "   ", "\n\t"):
        be = _NotesBackend()
        out = handlers.update_note(be, 7, note_id="a" * 24, title=empty)
        assert out.get("error") != "no_fields_to_update", (empty, out)
        assert be.calls[0][3] == {"title": empty}, empty


def test_update_note_refuses_a_name_that_is_not_a_string_before_the_backend():
    """``normalize_note_title`` הופכת טיפוס שאינו ``str`` ל"אין שם", ולכן בלי הסירוב קורא ישיר היה מוחק את
    השם השמור. ``invalid_title``, ואף שדה אחר מאותה קריאה לא נשלח ל-backend."""
    for bad in (7, 0, ["שם"], {"title": "שם"}, b"name"):
        be = _NotesBackend()
        out = handlers.update_note(be, 7, note_id="a" * 24, title=bad, color="green_light")
        assert out == {"ok": False, "error": "invalid_title"}, bad
        assert be.calls == [], bad


def test_update_note_rejects_empty_and_oversize_content():
    be = _NotesBackend()
    assert handlers.update_note(be, 7, note_id="a" * 24, content="  ")["error"] == "empty_content"
    out = handlers.update_note(be, 7, note_id="a" * 24, content="x" * (MAX_NOTE_CONTENT + 1))
    assert out["error"] == "content_too_long"
    assert be.calls == []


# -- scope filter + serialization (מול make_scope_id האמיתי) ---------------


def test_notes_scope_filter_matches_webapp_shape():
    from sticky_notes_scope import make_scope_id

    sid = make_scope_id(42, "Notes.md")
    assert sid is not None and sid.startswith("user:42:file:")
    assert len(sid.rsplit(":", 1)[-1]) == 16  # 16 תווי hex
    # נרמול רווחים ואותיות — שמות שקולים מקבלים אותו scope
    assert make_scope_id(42, "  notes.MD ") == sid
    assert make_scope_id(42, "notes  .md") == make_scope_id(42, "notes .md")

    q = _notes_scope_filter(42, sid, ["id1", "id2"])
    assert q == {"user_id": 42, "$or": [{"scope_id": sid}, {"file_id": {"$in": ["id1", "id2"]}}]}
    assert _notes_scope_filter(42, sid, []) == {"user_id": 42, "$or": [{"scope_id": sid}]}


def test_notes_scope_filter_without_clauses_matches_nothing():
    """בלי scope ובלי related — שאילתה שלא תופסת דבר, לא "הכול".

    הטענה כאן הייתה קודם ``== {"user_id": 42}``, כלומר היא **קיבעה באג**:
    שאילתה כזו מחזירה את כל הפתקים של המשתמש במקום את הפתקים של הקובץ
    שהתבקש. היום המסלול הזה לא נגיש, כי ``scope_id`` תמיד מחושב משם קובץ
    לא-ריק — אבל עם פתקי לוח, פתק שאינו שייך לשום קובץ היה נשאב לתשובה של
    ``list_notes`` על קובץ אקראי.

    ``{"_id": {"$in": []}}`` הוא הביטוי המפורש ל"אין לי לפי מה לחפש".
    """
    assert _notes_scope_filter(42, None, []) == {"user_id": 42, "_id": {"$in": []}}


#: הצורה של כל תשובה שמחזירה פתק בודד או רשימה עם גופים — ``backend._as_note`` עם הארגומנטים
#: של המסלול. ``READ``: ``codekeeper_get_note`` והרשימות (היעד מחוץ ל-``note``); ``WRITE``: תשובת
#: כתיבה לסוכן (בלי הגוף, היעד בתוך ``note``). הבדיקות דרך הכלים — ``tests/test_mcp_note_answer_shape.py``.
READ = {"body": True, "target_inside": False}
WRITE = {"body": False, "target_inside": True}


def test_as_note_serialization():
    """פתק קובץ בצורה המלאה: מה שחוזר, ולא יותר — כתוב ביד ולא נגזר מ-``_NOTE_FIELDS``."""
    import datetime as dt

    doc = {
        "_id": "OID",
        "file_id": "f" * 24,
        "content": "a &quot;b&quot;",
        "color": "#FFFFCC",
        "line_start": 3,
        "anchor_text": None,
        "is_minimized": False,
        "created_at": dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc),
        "updated_at": dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc),
        "position_x": 120,  # שדה ויזואלי — לא נחשף
    }
    out = _as_note(doc, **READ)
    assert out["id"] == "OID"
    assert out["content"] == "a &quot;b&quot;"  # כמו שהוא שמור; עד אוקטובר 2026 פוענח
    assert out["line_start"] == 3
    assert out["created_at"].startswith("2026-01-01")
    assert out["updated_at"].startswith("2026-01-02")
    assert set(out) == {
        "id",
        "content",
        # צבע שבפלטה חוזר כמזהה שלו בלבד — ראו ``test_as_note_gives_the_agent_one_shape_for_a_colour``.
        "color_id",
        # עיגון לקובץ, בפתק קובץ — גם ``anchor_text: null``: השדה רלוונטי לסוג, והערך ריק.
        "line_start",
        "anchor_text",
        "created_at",
        "updated_at",
    }
    assert out["anchor_text"] is None
    # בלי מצב ממשק (``is_minimized`` לא נשלח), בלי שם (אין), בלי שדות של לוח או ריפו, ובלי
    # ארכיון ונעיצה ריקים.


def test_as_note_gives_the_agent_one_shape_for_a_colour():
    """**אותו צבע, אותה תשובה — פעם אחת, ובלי קשר אם המיגרציה כבר רצה על הפתק.**

    במסד יושב מזהה מהפלטה (``yellow``) או ``hex`` legacy, ושתי הצורות חיות זו לצד זו. עד אוקטובר
    2026 ``color`` הועתק גולמי, וסוכן שקרא שני פתקים באותו צבע קיבל שני ערכים שונים. אחר כך חזרו
    שניהם — ``color`` ב-``hex`` ו-``color_id`` — שהם אותה עובדה פעמיים. היום: ``color_id`` כשהצבע
    בפלטה, ואחרת ``color`` (``hex``); ובתשובות שהתצוגה בתוך Claude קוראת — ``color`` ב-``hex`` תמיד.
    """
    same_colour_two_ways = [_as_note({"_id": "x", "color": raw}, **READ) for raw in ("yellow", "#FFFFCC")]
    assert [n.get("color_id") for n in same_colour_two_ways] == ["yellow", "yellow"]
    assert all("color" not in n for n in same_colour_two_ways), same_colour_two_ways

    # צבע שאינו בפלטה ממשיך להיראות כפי שנראה — ב-``hex``, ובלי ``color_id`` ריק לצידו.
    legacy = _as_note({"_id": "x", "color": "#AABBCC"}, **READ)
    assert legacy["color"] == "#aabbcc" and "color_id" not in legacy

    # מסמך בלי ``color`` כלל נצבע בגוון ברירת המחדל, ולא ``None`` לשדה שמוצהר כ-``hex``.
    assert _as_note({"_id": "x"}, **READ)["color"] == "#ffffcc"

    # התצוגה בתוך Claude צובעת לפי ``color``: שם ``hex`` גם לצבע שבפלטה, ורק הוא.
    for_view = _as_note({"_id": "x", "color": "yellow"}, **READ, color_hex=True)
    assert for_view["color"] == "#ffffcc" and "color_id" not in for_view


def test_as_note_reports_where_a_board_note_sits_once():
    """``board_id`` אינו קישוט — בלעדיו תשובת כתיבה לא אומרת כלום על מיקום. אבל הוא חוזר **פעם אחת**:
    בתשובת כתיבה בתוך ``note``, ובקריאה מחוץ לו (``target`` של ``get_note``, ראש הרשימה)."""
    doc = {"_id": "OID", "content": "x", "board_id": "b1", "mode": "screen"}

    assert _as_note(doc, **WRITE)["board_id"] == "b1"
    assert "board_id" not in _as_note(doc, **READ)


def test_ui_state_returns_only_when_the_call_wrote_it():
    """``mode`` ו-``is_minimized`` הם מצב ממשק: חוזרים רק כשהשדה נשלח בקריאה, כדי שהסוכן יראה שהשינוי
    נקלט — ולא בכל קריאה."""
    doc = {"_id": "OID", "content": "x", "board_id": "b1", "mode": "screen", "is_minimized": True}

    quiet = _as_note(doc, **WRITE)
    assert "mode" not in quiet and "is_minimized" not in quiet and quiet["board_id"] == "b1"
    loud = _as_note(doc, **WRITE, sent=("mode", "is_minimized"))
    assert loud["mode"] == "screen" and loud["is_minimized"] is True


def test_as_note_carries_no_board_fields_for_a_file_note():
    """פתק קובץ אינו נושא את השדות של לוח וריפו כלל — לא כ-``null`` ולא ריקים — ונושא את העיגון שלו."""
    out = _as_note({"_id": "OID", "content": "x", "file_id": "f1", "line_start": 5}, **WRITE)

    assert out["line_start"] == 5
    assert not {"board_id", "mode", "repo_name", "repo_path"} & set(out), out


# ---------- לוחות פתקים ----------
#
# עד כאן ה-MCP הכיר רק פתקים שצמודים לקובץ. הלוחות הם משטח שני לאותם
# פתקים, ולכן הבדיקות כאן מתמקדות בשני דברים שהם **לא** חיווט: בעלות, ותקרה
# שמתנהגת נכון כשהספירה נכשלת.

from mcp_server import handlers as _h  # noqa: E402


class _BoardsBackend:
    """Backend מדומה בפייתון טהור, בתבנית ``_NotesBackend`` שכבר בקובץ."""

    def __init__(self):
        self.calls = []

    def list_boards(self, user_id):
        self.calls.append(("list_boards", user_id))
        return {"ok": True, "count": 1, "boards": [{"id": "a" * 24, "name": "לוח עבודה"}]}

    def list_board_notes(self, user_id, *, board_id, include_content=True):
        self.calls.append(("list_board_notes", user_id, board_id))
        self.include_content = include_content
        return {"ok": True, "board_id": board_id, "count": 0, "notes": []}

    def create_board_note(self, user_id, *, board_id, content, color, mode, title="", mode_sent=False):
        # ``mode_sent`` נרשם בצד — הדמה הורחבה ולא עוקפה, וצורת הטאפל שהטסטים מפרקים לא זזה.
        self.calls.append(("create_board_note", user_id, board_id, content, color, mode, title))
        self.mode_sent = mode_sent
        return {"ok": True, "note": {"id": "n1", "board_id": board_id, "mode": mode}}


_VALID_BOARD = "a" * 24


def test_board_id_must_be_an_object_id():
    """מזהה פגום נעצר בשער, בלי לגעת במסד.

    בלי הבדיקה הזו כל מחרוזת הייתה עוברת ל-``ObjectId(...)`` ומייצרת חריגה
    במקום תשובה מסודרת.
    """
    b = _BoardsBackend()

    for bad in ("", "   ", "not-an-id", "a" * 23, "z" * 24):
        res = _h.list_board_notes(b, 7, board_id=bad)
        assert res == {"ok": False, "error": "invalid_board_id"}, bad

    assert b.calls == [], "מזהה פגום לא אמור להגיע ל-backend"


def test_create_board_note_also_gates_on_the_board_id():
    """הכתיבה נעצרת על מזהה פגום בדיוק כמו הקריאה.

    שני ה-handlers חולקים את אותו שער; בלי בדיקה מקבילה, שינוי באחד היה
    יכול להשאיר את השני פתוח.
    """
    b = _BoardsBackend()

    for bad in ("", "   ", "not-an-id", "a" * 23, "z" * 24):
        res = _h.create_board_note(b, 7, board_id=bad, content="x")
        assert res == {"ok": False, "error": "invalid_board_id"}, bad

    assert b.calls == [], "מזהה פגום לא אמור להגיע ל-backend"


def test_create_board_note_rejects_empty_and_overlong_content():
    from sticky_notes_target import MAX_NOTE_CHARS

    b = _BoardsBackend()

    assert _h.create_board_note(b, 7, board_id=_VALID_BOARD, content="   ")["error"] == "empty_content"

    over = _h.create_board_note(b, 7, board_id=_VALID_BOARD, content="א" * (MAX_NOTE_CHARS + 1))
    assert over["error"] == "content_too_long"
    assert over["max"] == MAX_NOTE_CHARS

    assert b.calls == []


def test_create_board_note_rejects_anchored_mode():
    """``anchored`` דורש שורות מקור, ובלוח אין כאלה.

    פתק כזה היה מחשב מיקום מול עוגן שאינו קיים — כלומר פתק שנעלם. זו הסיבה
    ש-``is_valid_board_mode`` נפרד מ-``is_valid_mode``.
    """
    b = _BoardsBackend()

    res = _h.create_board_note(b, 7, board_id=_VALID_BOARD, content="x", mode="anchored")

    assert res["error"] == "invalid_mode"
    assert res["allowed"] == ["surface", "screen"]
    assert b.calls == []


def test_create_board_note_normalizes_the_title():
    """שם מנורמל לפני שהוא מגיע למסד: רווחים, שורות, ואורך.

    שם רב-שורות היה שובר את שורת הכפתורים, ושם ריק חייב להישאר ריק כדי
    שהשדה כלל לא ייכתב — אחרת הוא נכנס לאינדקס הייחודי ומתנגש.
    """
    from sticky_notes_target import MAX_NOTE_TITLE

    b = _BoardsBackend()
    _h.create_board_note(b, 7, board_id=_VALID_BOARD, content="x", title="  שם\nעם שורות  ")
    assert b.calls[0][6] == "שם עם שורות"

    b2 = _BoardsBackend()
    _h.create_board_note(b2, 7, board_id=_VALID_BOARD, content="x", title="   ")
    assert b2.calls[0][6] == "", "שם ריק נשאר ריק, והשדה לא ייכתב"

    b3 = _BoardsBackend()
    _h.create_board_note(b3, 7, board_id=_VALID_BOARD, content="x", title="א" * 200)
    assert len(b3.calls[0][6]) == MAX_NOTE_TITLE


def test_create_board_note_normalizes_color_and_mode():
    b = _BoardsBackend()

    # **צבע שלא נתבקש** נופל לברירת המחדל; צבע שנתבקש ואינו קיים נדחה,
    # וזה נבדק ב-``test_an_unusable_colour_is_rejected_on_create_...``.
    _h.create_board_note(b, 7, board_id=_VALID_BOARD, content="שלום")

    _, _, _, content, color, mode, _title = b.calls[0]
    assert content == "שלום"
    assert color == _h.DEFAULT_NOTE_COLOR, "בלי בקשת צבע — ברירת המחדל, כמו ביצירת פתק קובץ"
    assert mode == "surface", "ברירת המחדל בלוח"
    # הסוכן לא בחר ``mode``, ולכן התשובה לא תחזיר אותו (מצב ממשק חוזר רק כשהקריאה קבעה אותו).
    assert b.mode_sent is False

    _h.create_board_note(b, 7, board_id=_VALID_BOARD, content="שלום", mode="SCREEN")
    assert b.calls[-1][5] == "screen" and b.mode_sent is True


# ---------- מכונת המצבים של אינדקס השם ב-MCP ----------
#
# ``create_board_note`` מבטיח ``duplicate_title``. ההבטחה נשענת על אינדקס
# שנבנה כאן, ולכן מסלולי הכשל שלה הם חלק מהחוזה ולא פרט פנימי.


class _IndexSpyColl:
    """אוסף מדומה שסופר קריאות ומאפשר לשלוט בתוצאת הבנייה."""

    def __init__(self):
        self.index_calls = 0
        self.find_calls = []
        self.inserted = []
        self.result = True
        self.raises = False
        self.read_preferences = []

    # -- מה ש-``ensure_title_index`` המדומה תצרוך --
    def create_index(self, *a, **k):
        return None

    def index_information(self):
        return {}

    # -- מה ש-``title_is_taken`` צורכת --
    def find_one(self, query, projection=None):
        self.find_calls.append(query)
        for doc in self.inserted:
            if all(doc.get(k) == v for k, v in query.items() if not isinstance(v, dict)):
                return doc
        return None

    def insert_one(self, doc):
        # כמו pymongo (4.15.3, ``synchronous/collection.py``, ``insert_one``): ``_id``
        # נוסף למסמך כשאין בו, וזה ה-``inserted_id`` שחוזר. בלי זה הקריאה החוזרת
        # של היצירה לפי ``_id`` לא הייתה מוצאת את מה שנכתב.
        doc.setdefault("_id", len(self.inserted) + 1)
        self.inserted.append(dict(doc))

        class _R:
            inserted_id = doc["_id"]

        return _R()

    def with_options(self, codec_options=None, read_preference=None, write_concern=None,
                     read_concern=None):
        """``Collection.with_options`` של pymongo (4.15.3): אותם מסמכים, אותו אוסף.

        שמות הפרמטרים של pymongo, כך שטעות בשם נופלת כאן כמו מול אוסף אמיתי. הקריאה
        החוזרת של יצירת פתק מבקשת דרכו ``ReadPreference.PRIMARY``; בזיכרון אין משני.
        """
        self.read_preferences.append(read_preference)
        return self

    def count_documents(self, *a, **k):
        return len(self.inserted)


def _verified(b, *which):
    """מסמן אינדקסים כמאומתים — כלומר בלי מסלול הגיבוי בקוד.

    נוגע ב-``_IndexGate`` ולא בדגל מחרוזתי, כי זה הייצוג שהקוד מחזיק.
    """
    from mcp_server.backend import _IndexGate

    gates = b.__dict__.setdefault("_enforced_index_gates", {})
    for w in which:
        gate = gates.setdefault(w, _IndexGate())
        gate.ok = True
    return b


def _backend_with(coll, monkeypatch, clock):
    """``ProductionBackend`` בלי ה-``__init__`` הכבד, עם שעון נשלט."""
    from mcp_server.backend import ProductionBackend
    import mcp_server.backend as backend_mod

    monkeypatch.setattr(backend_mod._time, "monotonic", lambda: clock["now"])
    b = ProductionBackend.__new__(ProductionBackend)
    b._notes_idx_done = True
    b._raw_mongo = lambda: {"sticky_notes": coll}
    return b


def test_a_failed_index_build_is_retried_only_after_the_cooldown(monkeypatch):
    """דגל "ניסינו" שנדלק לפני הניסיון משבית את האכיפה לכל חיי התהליך.

    כאן הוא מנסה שוב — אבל לא בכל קריאה, אחרת כל כלי משלם על בנייה
    כושלת. נופלת אם ההשהיה מוסרת, וגם אם הניסיון החוזר מוסר.
    """
    import sticky_notes_target

    clock = {"now": 500.0}
    coll = _IndexSpyColl()
    b = _backend_with(coll, monkeypatch, clock)
    attempts = []
    monkeypatch.setattr(
        sticky_notes_target, "ensure_title_index",
        lambda c: (attempts.append(clock["now"]), False)[1],
    )

    assert b._ensure_title_index(coll) is False
    assert b._ensure_title_index(coll) is False
    assert b._ensure_title_index(coll) is False
    assert len(attempts) == 1, f"נוסה {len(attempts)} פעמים בתוך חלון ההמתנה"

    clock["now"] += b._INDEX_RETRY_SECONDS + 1
    assert b._ensure_title_index(coll) is False
    assert len(attempts) == 2, "אחרי ההשהיה לא נוסה שוב"


def test_an_exception_during_the_build_is_not_fatal(monkeypatch):
    """חריגה בבנייה מחזירה ``False``, לא מפילה את הכלי."""
    import sticky_notes_target

    clock = {"now": 500.0}
    coll = _IndexSpyColl()
    b = _backend_with(coll, monkeypatch, clock)

    def _boom(_c):
        raise RuntimeError("mongo down")

    monkeypatch.setattr(sticky_notes_target, "ensure_title_index", _boom)

    assert b._ensure_title_index(coll) is False


def test_a_confirmed_index_is_never_rebuilt(monkeypatch):
    """אחרי אימות, אין יותר קריאות — וגם אין שאילתת גיבוי."""
    import sticky_notes_target

    clock = {"now": 500.0}
    coll = _IndexSpyColl()
    b = _backend_with(coll, monkeypatch, clock)
    attempts = []
    monkeypatch.setattr(
        sticky_notes_target, "ensure_title_index",
        lambda c: (attempts.append(1), True)[1],
    )

    assert b._ensure_title_index(coll) is True
    clock["now"] += 10_000
    assert b._ensure_title_index(coll) is True
    assert len(attempts) == 1


def test_create_board_note_falls_back_to_a_code_check_without_the_index(monkeypatch):
    """**זו ההבטחה שהכלי נותן, וזה מה שקורה כשאין מי שיאכוף אותה.**

    נופלת אם ``create_board_note`` מדלג על הגיבוי כשהאינדקס לא אומת.
    """
    import sticky_notes_target

    clock = {"now": 500.0}
    coll = _IndexSpyColl()
    b = _backend_with(coll, monkeypatch, clock)
    monkeypatch.setattr(sticky_notes_target, "ensure_title_index", lambda c: False)
    monkeypatch.setattr(b, "_notes_coll", lambda: coll)
    monkeypatch.setattr(b, "_canonical_board_id", lambda board: "b1", raising=False)
    monkeypatch.setattr(b, "_owned_board", lambda uid, bid: {"_id": "b1"}, raising=False)

    first = b.create_board_note(7, board_id="b1", content="a", color="#FFFFCC", mode="surface", title="טודו")
    assert first.get("ok") is True, first

    dup = b.create_board_note(7, board_id="b1", content="b", color="#FFFFCC", mode="surface", title="טודו")

    assert dup == {"ok": False, "error": "duplicate_title"}
    assert coll.find_calls, "הגיבוי לא נשאל בכלל"


def test_as_note_carries_a_repo_targets_two_halves():
    """תשובת כתיבה של פתק ריפו נושאת את **שני** חצאי היעד, עם הערכים של הפתק — בלעדיהם עדכון היה
    מדווח על פתק שאינו יושב בשום מקום. בקריאה הם מחוץ ל-``note``, ליד ``target``.

    נופל אם ``repo_name``/``repo_path`` יוסרו מ-``_NOTE_FIELDS``, וגם אם יוחזרו ריקים.
    """
    doc = {"_id": "OID", "repo_name": "CodeBot", "repo_path": "webapp/app.py"}
    out = _as_note(doc, **WRITE)

    assert out["repo_name"] == "CodeBot"
    assert out["repo_path"] == "webapp/app.py"
    assert not {"repo_name", "repo_path"} & set(_as_note(doc, **READ))


def test_a_half_repo_target_keeps_its_fields_inside_the_note():
    """פתק שהיעד שלו אינו חוקי (חצי ריפו — ``target: "unknown"``) מחזיר את שדות היעד שיש בהם ערך בתוך
    ``note`` גם בקריאה: ``note_target_ref`` שלו אינו נושא שדות, ושער פתקי הריפו נסגר עליו לפיהם."""
    out = _as_note({"_id": "OID", "repo_name": "CodeBot"}, **READ)

    assert out["repo_name"] == "CodeBot" and "repo_path" not in out


# ==========================================================================
# פתקי ריפו + חיפוש — היעד השלישי ב-MCP
#
# **מה שסטאב כאן אינו יכול לבדוק:** את ה-``partialFilterExpression`` בפועל.
# ``create_index`` של ``_IndexSpyColl`` מחזיר ``None`` וכל בדיקת כפילות
# עוברת, ולכן סוויטה ירוקה כאן **אינה** ראיה שהאינדקס הייחודי אוכף משהו.
# האכיפה עצמה נבדקת מול מונגו אמיתי, מחוץ לקובץ הזה.
# ==========================================================================

class _Cursor:
    """סמן מדומה: ``find(...).sort(...).limit(n)`` — כמו pymongo, שרשור עצל.

    ``limit`` **חותך בפועל**, כי הסנטינל של החיפוש (``want + 1``) נסמך על
    כך שהמסד מחזיר לכל היותר ``n`` — סמן שמתעלם מהתקרה היה מסתיר באג.
    """

    def __init__(self, rows):
        self._rows = list(rows)
        self.sorted_by = None
        self.limited_to = None

    def sort(self, key, direction=1):
        self.sorted_by = (key, direction)
        self._rows.sort(key=lambda r: r.get(key), reverse=direction < 0)
        return self

    def limit(self, n):
        self.limited_to = n
        self._rows = self._rows[:n]
        return self

    def __iter__(self):
        return iter(self._rows)


class _RepoNotesBackend:
    """Fake בתבנית ``_BoardsBackend``, מקליט kwargs ומחזיר הצלחה קבועה."""

    def __init__(self):
        self.calls = []

    def list_repo_notes(self, user_id, *, repo_name, repo_path):
        self.calls.append(("list", user_id, {"repo_name": repo_name, "repo_path": repo_path}))
        return {"ok": True, "repo_name": repo_name, "repo_path": repo_path, "notes": []}

    def create_repo_note(self, user_id, *, repo_name, repo_path, content, color, mode, title="",
                         mode_sent=False):
        self.calls.append(("create", user_id, {
            "repo_name": repo_name, "repo_path": repo_path, "content": content,
            "color": color, "mode": mode, "title": title, "mode_sent": mode_sent,
        }))
        return {"ok": True, "note": {"id": "n1", "repo_name": repo_name, "repo_path": repo_path}}

    def search_notes(self, user_id, *, query, limit, is_admin, search_content=False, content_query=None,
                     include_archived=False):
        # ה-fake מקליט **את כל** מה שה-backend האמיתי מקבל. השמטת ארגומנט
        # מההקלטה הופכת כל בדיקה עליו ל-KeyError, ומוטציה שמפסיקה להעביר
        # אותו ב-handler לבלתי-נתפסת.
        self.calls.append(("search", user_id, {
            "query": query, "limit": limit, "is_admin": is_admin,
            "search_content": search_content, "content_query": content_query,
            "include_archived": include_archived,
        }))
        return {"ok": True, "query": query, "count": 0, "truncated": False, "notes": []}

    @property
    def last_kwargs(self):
        return self.calls[-1][2]


def _both_repo_paths(backend, **kw):
    """שני המסלולים, עם אותם ארגומנטים — לבדיקת זהות השערים."""
    return (
        handlers.list_repo_notes(backend, 7, repo_name=kw["repo_name"], repo_path=kw["repo_path"]),
        handlers.create_repo_note(backend, 7, content="שלום", **kw),
    )


def test_a_blank_repo_name_never_reaches_the_backend():
    b = _RepoNotesBackend()
    for res in _both_repo_paths(b, repo_name="  ", repo_path="a.py"):
        assert res == {"ok": False, "error": "invalid_repo_name"}
    assert b.calls == []


def test_a_repo_name_with_a_slash_is_rejected():
    """``owner/repo`` אינו מה ש-``repo_metadata`` מחזיק — פתק כזה לא יימצא לעולם."""
    b = _RepoNotesBackend()
    for res in _both_repo_paths(b, repo_name="amirbiron/CodeBot", repo_path="a.py"):
        assert res["error"] == "invalid_repo_name"
    assert b.calls == []


def test_path_traversal_is_rejected_in_both_paths():
    """``..`` נדחה — ולא "מנוקה" לנתיב אחר, שהיה שקט וגרוע יותר."""
    b = _RepoNotesBackend()
    for res in _both_repo_paths(b, repo_name="CodeBot", repo_path="../../etc/passwd"):
        assert res == {"ok": False, "error": "invalid_repo_path"}
    assert b.calls == []


def test_the_path_is_normalized_before_the_backend_sees_it():
    """**הנרמול בהנדלר, לא ב-backend.**

    ``repo_files`` שומר נתיבים בצורת git הגולמית. בלי המעבר הזה
    ``./webapp/../a.py`` היה שאילתה שאינה מוצאת דבר — בלי שום שגיאה,
    כלומר "אין פתקים" על קובץ שיש לו.
    """
    b = _RepoNotesBackend()
    handlers.list_repo_notes(b, 7, repo_name="CodeBot", repo_path="./webapp/../a.py")

    assert b.last_kwargs["repo_path"] == "a.py"


def test_both_repo_paths_derive_the_same_gates():
    """שני מסלולים עם שערים שונים = שני מושגים שונים של "יעד חוקי"."""
    b = _RepoNotesBackend()
    for bad in ("  ", "amirbiron/CodeBot", "x" * 200):
        listed, created = _both_repo_paths(b, repo_name=bad, repo_path="a.py")
        assert listed["error"] == created["error"] == "invalid_repo_name", bad
    for bad in ("", "   ", "../x"):
        listed, created = _both_repo_paths(b, repo_name="CodeBot", repo_path=bad)
        assert listed["error"] == created["error"] == "invalid_repo_path", bad
    assert b.calls == []


def test_create_repo_note_rejects_empty_and_overlong_content():
    b = _RepoNotesBackend()
    kw = {"repo_name": "CodeBot", "repo_path": "a.py"}
    assert handlers.create_repo_note(b, 7, content="   ", **kw)["error"] == "empty_content"
    long = handlers.create_repo_note(b, 7, content="א" * (MAX_NOTE_CONTENT + 1), **kw)
    assert long == {"ok": False, "error": "content_too_long", "max": MAX_NOTE_CONTENT}
    assert b.calls == []


def test_create_repo_note_rejects_anchored_mode():
    """``anchored`` דורש שורות DOM. התצוגה כאן היא CodeMirror, שאינו מרנדר
    שורות מחוץ למסך — פתק כזה היה מחשב מיקום מול עוגן שאינו קיים.

    נופלת אם הבדיקה תוחלף ב-``is_valid_mode``, שמכיר ``anchored``.
    """
    b = _RepoNotesBackend()
    res = handlers.create_repo_note(
        b, 7, repo_name="CodeBot", repo_path="a.py", content="שלום", mode="anchored"
    )
    assert res == {"ok": False, "error": "invalid_mode", "allowed": ["surface", "screen"]}
    assert b.calls == []


def test_create_repo_note_normalizes_title_color_and_mode():
    b = _RepoNotesBackend()
    handlers.create_repo_note(
        b, 7, repo_name="CodeBot", repo_path="a.py", content="שלום",
        mode=None, title="  שם   ארוך \n שני ",
    )
    kw = b.last_kwargs
    # בלי בקשת צבע — ברירת המחדל. צבע שנתבקש ואינו קיים נדחה, ונבדק
    # ב-``test_an_unusable_colour_is_rejected_on_create_...``.
    assert kw["color"] == DEFAULT_NOTE_COLOR
    assert kw["mode"] == "surface"
    assert kw["title"] == "שם ארוך שני"


# -- חיפוש --------------------------------------------------------------

def test_an_empty_query_never_reaches_the_backend():
    b = _RepoNotesBackend()
    for q in ("", "   ", None, ["a"]):
        assert handlers.search_notes(b, 7, is_admin=False, query=q)["error"] == "empty_query"
    assert b.calls == []


def test_a_query_longer_than_any_possible_title_is_rejected():
    """**זו לא קפדנות — זו הימנעות מתשובה לשאלה אחרת.**

    שם פתק חסום ב-``MAX_NOTE_TITLE``, ולכן שאילתה ארוכה ממנו לא תתפוס
    דבר. קיצוץ שקט שלה היה מחזיר תוצאות עבור **קידומת**, והקורא היה מבין
    אותן כתשובה לשאילתה המלאה.

    נופלת אם החיתוך יחזור: ``normalize_note_title`` כבר חותך ל-80, ולכן
    בדיקת אורך על הפלט שלו היא תמיד ``False``. הבדיקה חייבת לרוץ על
    הקנוניזציה **בלי** התקרה.
    """
    from sticky_notes_target import MAX_NOTE_TITLE

    b = _RepoNotesBackend()
    res = handlers.search_notes(b, 7, is_admin=False, query="א" * (MAX_NOTE_TITLE + 1))

    assert res == {"ok": False, "error": "query_too_long", "max": MAX_NOTE_TITLE}
    assert b.calls == []


def test_the_query_is_canonicalized_like_a_stored_title():
    """שם נשמר מכווץ לשורה אחת; שאילתה שאינה עוברת אותו נרמול לא תתפוס אותו."""
    b = _RepoNotesBackend()
    handlers.search_notes(b, 7, is_admin=False, query="  5   PR \n ")

    assert b.last_kwargs["query"] == "5 PR"
    assert b.last_kwargs["search_content"] is False


def test_content_search_forwards_the_flag_and_both_needles():
    """הדלקת הדגל מוסיפה חיפוש-גוף — היא אינה מחליפה את חיפוש-השם.

    מחט השם נשארת קנונית (כמו שהשם נשמר) ומחט התוכן משמרת את הרווחים
    (כמו שהתוכן נשמר). מחט אחת לשניהם הייתה שוברת בדיוק אחד מהם.
    """
    b = _RepoNotesBackend()
    handlers.search_notes(b, 7, is_admin=False, query="  5   PR \n ", search_content=True)

    assert b.last_kwargs["search_content"] is True
    assert b.last_kwargs["query"] == "5 PR"
    assert b.last_kwargs["content_query"] == "5   PR"


def test_the_search_limit_is_clamped_and_not_rejected():
    """מספר גדול מדי הוא בקשה לרוחב, לא שגיאה."""
    from mcp_server.handlers import DEFAULT_NOTE_SEARCH_RESULTS, MAX_NOTE_SEARCH_RESULTS

    b = _RepoNotesBackend()
    for given, expected in (
        (9999, MAX_NOTE_SEARCH_RESULTS), (0, 1), (-5, 1),
        (None, DEFAULT_NOTE_SEARCH_RESULTS), ("שלוש", DEFAULT_NOTE_SEARCH_RESULTS), (7, 7),
    ):
        handlers.search_notes(b, 7, is_admin=False, query="a", limit=given)
        assert b.last_kwargs["limit"] == expected, given


def test_the_documented_search_limits_are_the_code_limits():
    """טבלת הקבועים ב-``docs/mcp-server.rst`` נוקבת בשלושת הקבועים של ``limit``, ובמודול שלהם.

    קובץ RST אינו יכול לגזור דבר (``prose-restates-code-fact``), ולכן הערך המצופה מחושב כאן
    מהקבועים, באותה צורה שהטבלה כותבת — כמו ``test_the_documented_cap_is_the_code_cap`` על
    ``MAX_EDIT_PAIRS`` ב-``tests/test_mcp_multi_edit.py``. המודול נבדק כי המשפט שמתחת לטבלה
    משייך קבוע בלי מודול ל-``repo_handlers.py``, והקבועים האלה אינם שם. תיאור הפרמטר אינו
    צריך טסט כזה: הוא נבנה מהקבועים עצמם (``server._build_search_notes_limit_doc``).

    מוטציה שמפילה: לשנות קבוע בלי הטבלה, או להפך; או להשמיט מהשורה את ``mcp_server/handlers.py``.
    """
    from pathlib import Path

    from mcp_server.handlers import (
        DEFAULT_NOTE_SEARCH_RESULTS,
        MAX_NOTE_SEARCH_RESULTS,
        MIN_NOTE_SEARCH_RESULTS,
    )

    page = (Path(__file__).resolve().parent.parent / "docs" / "mcp-server.rst").read_text(encoding="utf-8")
    lines = page.splitlines()
    row = lines.index(
        "   * - ``MIN_NOTE_SEARCH_RESULTS`` · ``DEFAULT_NOTE_SEARCH_RESULTS`` · ``MAX_NOTE_SEARCH_RESULTS``"
    )
    assert lines[row + 1].strip() == (
        f"- {MIN_NOTE_SEARCH_RESULTS:,} · {DEFAULT_NOTE_SEARCH_RESULTS:,} · {MAX_NOTE_SEARCH_RESULTS:,}"
    )
    assert "``mcp_server/handlers.py``" in lines[row + 2]


# -- backend של פתקי ריפו ------------------------------------------------

class _RepoDB:
    """ידית מסד מזויפת: גם ``["sticky_notes"]`` וגם ``.repo_metadata``.

    ``ProductionBackend`` ניגש לפתקים באינדוקס ולמניפסט בתכונה, ולכן
    ה-fake חייב לתמוך בשניהם — בדיוק כמו ``pymongo.Database``.
    """

    def __init__(self, coll, *, repos=("CodeBot",), files=(("CodeBot", "a.py"),),
                 meta_fails=False, files_fail=False):
        self._coll = coll
        self._repos, self._files = repos, files
        self._meta_fails, self._files_fail = meta_fails, files_fail
        self.file_queries = []

    def __getitem__(self, name):
        assert name == "sticky_notes", name
        return self._coll

    class _Meta:
        def __init__(self, outer): self._o = outer
        def distinct(self, field):
            if self._o._meta_fails:
                raise RuntimeError("db down")
            return list(self._o._repos)

    class _Files:
        def __init__(self, outer): self._o = outer
        def find_one(self, query, projection=None):
            self._o.file_queries.append(query)
            if self._o._files_fail:
                raise RuntimeError("db down")
            pair = (query.get("repo_name"), query.get("path"))
            return {"_id": 1} if pair in self._o._files else None

    @property
    def repo_metadata(self): return self._Meta(self)

    @property
    def repo_files(self): return self._Files(self)


def _repo_backend(db, monkeypatch, *, admin=False):
    from mcp_server.backend import ProductionBackend

    b = ProductionBackend.__new__(ProductionBackend)
    b._notes_idx_done = True
    # האינדקס מאומת ← בלי מסלול הגיבוי
    _verified(b, _EnforcedIndex.REPO_TITLE, _EnforcedIndex.BOARD_TITLE)
    b._raw_mongo = lambda: db
    monkeypatch.setitem(__import__("sys").modules, "user_roles",
                        type("M", (), {"is_admin": staticmethod(lambda uid: admin)}))
    return b


def test_a_missing_mirrored_repo_is_rejected_before_any_write(monkeypatch):
    coll = _IndexSpyColl()
    b = _repo_backend(_RepoDB(coll, repos=("Other",)), monkeypatch)

    res = b.create_repo_note(7, repo_name="CodeBot", repo_path="a.py",
                             content="שלום", color="#FFFFCC", mode="surface")

    assert res["error"] == "repo_not_found"
    assert coll.inserted == []


def test_a_missing_path_is_rejected_before_any_write(monkeypatch):
    coll = _IndexSpyColl()
    b = _repo_backend(_RepoDB(coll, files=()), monkeypatch)

    res = b.create_repo_note(7, repo_name="CodeBot", repo_path="gone.py",
                             content="שלום", color="#FFFFCC", mode="surface")

    assert res["error"] == "repo_file_not_found"
    assert coll.inserted == []


def test_a_failed_manifest_is_fail_closed_and_says_so(monkeypatch):
    """**"לא נענה" אינו "לא קיים".**

    ההבדל אינו סמנטי: "לא קיים" מזמין את הקורא לתקן את הנתיב, וזו עצה
    שגויה כשהמסד פשוט לא ענה. נופלת אם ``None`` ייקרא כ"חסר".
    """
    coll = _IndexSpyColl()

    b = _repo_backend(_RepoDB(coll, meta_fails=True), monkeypatch)
    assert b.create_repo_note(7, repo_name="CodeBot", repo_path="a.py",
                              content="x", color="#FFFFCC", mode="surface")["error"] == \
        "repo_list_unavailable"

    b2 = _repo_backend(_RepoDB(_IndexSpyColl(), files_fail=True), monkeypatch)
    assert b2.create_repo_note(7, repo_name="CodeBot", repo_path="a.py",
                               content="x", color="#FFFFCC", mode="surface")["error"] == \
        "repo_file_unavailable"

    assert coll.inserted == []


def test_the_per_file_cap_is_enforced_on_an_admin(monkeypatch):
    """**זה הטסט שכל ה-``False`` בלולאת המכסות קיים בשבילו.**

    כל הקוראים למשטח הזה הם אדמינים, ולכן ריוויואר ש"יסדר" את ה-``False``
    ל-``is_admin_user`` יהפוך תקרה של 20 לתקרה שאינה נאכפת על **אף אחד** —
    בלי ששום טסט אחר יבחין.
    """
    from sticky_notes_target import MAX_NOTES_PER_REPO_FILE

    coll = _IndexSpyColl()
    coll.count_documents = lambda *a, **k: MAX_NOTES_PER_REPO_FILE
    b = _repo_backend(_RepoDB(coll), monkeypatch, admin=True)

    res = b.create_repo_note(7, repo_name="CodeBot", repo_path="a.py",
                             content="שלום", color="#FFFFCC", mode="surface")

    assert res["error"] == "too_many_notes"
    assert res["max"] == MAX_NOTES_PER_REPO_FILE
    assert coll.inserted == []


def test_the_per_user_cap_does_exempt_an_admin(monkeypatch):
    """הצד השני: הפטור הכללי נשמר, אחרת ה-``False`` שמעל היה סתם קפדנות.

    התקרה-לקובץ מרוצה (0 פתקים על הקובץ), התקרה-למשתמש חצויה — ואדמין עובר.
    """
    from sticky_notes_target import MAX_NOTES_PER_USER

    coll = _IndexSpyColl()
    seen = []

    def _count(query, *a, **k):
        seen.append(query)
        return 0 if "repo_name" in query else MAX_NOTES_PER_USER

    coll.count_documents = _count
    b = _repo_backend(_RepoDB(coll), monkeypatch, admin=True)

    res = b.create_repo_note(7, repo_name="CodeBot", repo_path="a.py",
                             content="שלום", color="#FFFFCC", mode="surface")

    assert res["ok"] is True
    assert len(seen) == 2  # שתי התקרות אכן נבדקו
    assert len(coll.inserted) == 1


def test_a_failed_count_rejects_rather_than_opening_the_cap(monkeypatch):
    """תקרה שנפתחת לרווחה בדיוק כשהמסד מתקשה אינה תקרה.

    הקוד נגזר ממצב הספירה ולא מטקסט החריגה — טקסט חריגה בתשובה הוא דלף
    ממתין.
    """
    coll = _IndexSpyColl()

    def _boom(*a, **k):
        raise RuntimeError("db down")

    coll.count_documents = _boom
    b = _repo_backend(_RepoDB(coll), monkeypatch)

    res = b.create_repo_note(7, repo_name="CodeBot", repo_path="a.py",
                             content="שלום", color="#FFFFCC", mode="surface")

    assert res["error"] == "note_quota_unknown"
    assert res["count"] is None
    assert coll.inserted == []


def test_the_stored_note_carries_both_halves_of_the_target(monkeypatch):
    coll = _IndexSpyColl()
    b = _repo_backend(_RepoDB(coll), monkeypatch)

    b.create_repo_note(7, repo_name="CodeBot", repo_path="a.py",
                       content="שלום", color="#FFFFCC", mode="surface", title="שם")

    doc = coll.inserted[0]
    assert doc["repo_name"] == "CodeBot" and doc["repo_path"] == "a.py"
    assert "board_id" not in doc and "file_id" not in doc  # יעד אחד בלבד


def test_a_repo_note_without_a_title_stores_no_title_field(monkeypatch):
    """``title: ""`` היה נכנס לאינדקס הייחודי, ושני פתקים כאלה היו מתנגשים."""
    coll = _IndexSpyColl()
    b = _repo_backend(_RepoDB(coll), monkeypatch)

    b.create_repo_note(7, repo_name="CodeBot", repo_path="a.py",
                       content="שלום", color="#FFFFCC", mode="surface", title="")

    assert "title" not in coll.inserted[0]


def test_orphaned_is_flagged_only_on_an_explicit_missing_file(monkeypatch):
    """**תקלת מסד חולפת אינה מסמנת קובץ חי כמיותם.**

    ובכל שלושת המצבים הפתקים עצמם חוזרים: קובץ שנמחק מהריפו אינו סיבה
    להעלים את מה שנכתב עליו.
    """
    coll = _IndexSpyColl()
    coll.inserted.append({"_id": 1, "repo_name": "CodeBot", "repo_path": "a.py"})
    coll.find = lambda q, *a, **k: _Cursor(list(coll.inserted))

    present = _repo_backend(_RepoDB(coll), monkeypatch).list_repo_notes(
        7, repo_name="CodeBot", repo_path="a.py")
    missing = _repo_backend(_RepoDB(coll, files=()), monkeypatch).list_repo_notes(
        7, repo_name="CodeBot", repo_path="a.py")
    unknown = _repo_backend(_RepoDB(coll, files_fail=True), monkeypatch).list_repo_notes(
        7, repo_name="CodeBot", repo_path="a.py")

    assert "orphaned" not in present
    assert missing["orphaned"] is True
    assert "orphaned" not in unknown          # ``None`` אינו "מיותם"
    assert present["count"] == missing["count"] == unknown["count"] == 1


def test_listing_normalizes_the_path_it_reports_back(monkeypatch):
    coll = _IndexSpyColl()
    coll.find = lambda q, *a, **k: _Cursor([])
    b = _repo_backend(_RepoDB(coll), monkeypatch)

    out = b.list_repo_notes(7, repo_name="CodeBot", repo_path="./a.py")

    assert out["repo_path"] == "a.py"


# -- backend של החיפוש ----------------------------------------------------

class _SearchColl(_IndexSpyColl):
    """מקליט את השאילתה, הפרויקציה, המיון והתקרה שהחיפוש ביקש."""

    def __init__(self, rows=()):
        super().__init__()
        self.rows = list(rows)
        self.query = None
        self.projection = None
        self.cursor = None

    def find(self, query, projection=None):
        self.query, self.projection = query, projection
        self.cursor = _Cursor(self.rows)
        return self.cursor


class _SnippetColl:
    """``code_snippets`` מזויף — מקליט את השאילתות שהמילוי שולח."""

    def __init__(self, docs):
        self.docs = list(docs)
        self.queries = []

    def find(self, query, projection=None):
        self.queries.append(query)
        wanted = {str(o) for o in query.get("_id", {}).get("$in", [])}
        return [d for d in self.docs if str(d["_id"]) in wanted]


class _NoThreadHits:
    """אוסף ``note_threads`` שאין בו התאמה — מה שה-backend רואה כשאף תגובה לא תאמה.

    החיפוש בתגובות רץ רק עם ``search_content``; בטסטים כאן הוא אינו הנושא, ולכן אין פגיעות. הוא
    נבדק עם פגיעות ב-``tests/test_mcp_search_threads.py``, ומול מונגו אמיתי ב-
    ``tests/test_notes_search_threads_mongo.py``.
    """

    def aggregate(self, pipeline):
        return iter(())


def _search_backend(coll):
    from mcp_server.backend import ProductionBackend

    b = ProductionBackend.__new__(ProductionBackend)
    b._notes_idx_done = True
    threads = _NoThreadHits()
    b._raw_mongo = lambda: {"sticky_notes": coll, "note_threads": threads}
    return b


def _row(i, **kw):
    import datetime as dt
    base = {"_id": f"id{i}", "title": f"פתק {i}",
            "updated_at": dt.datetime(2026, 1, i + 1, tzinfo=dt.timezone.utc)}
    base.update(kw)
    return base


def test_search_never_asks_the_database_for_note_content():
    """**הפרויקציה נושאת משקל ואינה קוסמטיקה.**

    היא אוכפת "שם בלבד" בגבול המסד ולא בסמך הסריאלייזר, ובכך מנתקת את
    עלות החיפוש מגודל גוף הפתק (עד 20K תווים למסמך).

    נופלת אם הפרויקציה תוסר — ואז ``content`` נשלף לכל פגיעה.
    """
    coll = _SearchColl()
    _search_backend(coll).search_notes(7, query="פתק", limit=10, is_admin=False)

    assert coll.projection is not None
    assert "content" not in coll.projection
    assert set(coll.projection) >= {"title", "file_name", "board_id", "repo_name", "repo_path"}


def test_search_is_scoped_to_the_caller_and_escaped():
    coll = _SearchColl()
    _search_backend(coll).search_notes(7, query="a.py", limit=10, is_admin=False)

    assert coll.query["user_id"] == 7
    assert coll.query["title"]["$regex"] == "a\\.py"   # הנקודה מנוטרלת


def test_a_content_query_with_a_nul_never_reaches_the_database():
    """מחט התוכן מגיעה ל-``search_notes`` בנפרד, ולכן הבדיקה של ה-handler אינה מכסה אותה.

    ``note_search_filter`` בודק כל מחט שהוא הופך ל-``$regex`` ומעלה ``ValueError`` לפני
    ``find`` — ולא ``BadValue`` מהמסד באמצע הקריאה.
    """
    import pytest as _pytest

    coll = _SearchColl()
    with _pytest.raises(ValueError):
        _search_backend(coll).search_notes(
            7, query="ok", limit=10, search_content=True, content_query="a\x00b", is_admin=False
        )
    assert coll.query is None


def test_search_asks_for_one_row_beyond_the_limit():
    """**``truncated`` הוא עובדה ולא ניחוש.**

    שורה נוספת שחזרה היא ראיה שיש עוד; ספירה ששווה לתקרה אינה ראיה לכלום.
    נופלת אם ה-``+ 1`` יוסר.
    """
    coll = _SearchColl(rows=[_row(i) for i in range(10)])
    out = _search_backend(coll).search_notes(7, query="פתק", limit=3, is_admin=False)

    assert coll.cursor.limited_to == 4
    assert out["truncated"] is True
    assert out["count"] == 3            # שורת הסנטינל נחתכה ואינה מוחזרת
    assert len(out["notes"]) == 3


def test_search_reports_no_truncation_when_the_page_is_not_full():
    coll = _SearchColl(rows=[_row(i) for i in range(2)])
    out = _search_backend(coll).search_notes(7, query="פתק", limit=5, is_admin=False)

    assert out["truncated"] is False and out["count"] == 2


def test_search_echoes_the_limit_it_ran_with_even_when_nothing_was_cut():
    """``limit`` בתשובה הוא המספר שהשאילתה רצה איתו, ומופיע גם כשלא נחתך כלום.

    **גם כשלא נחתך כלום**, כי ההד אינו אזהרה על חיתוך אלא עובדה על הבקשה: סוכן שלא שלח
    ``limit`` צריך לראות את ברירת המחדל גם בתשובה קצרה. ו**המספר של השאילתה**, כי הוא זה
    שקבע מה חזר — הסנטינל מבקש ממנו שורה אחת יותר.

    מוטציה שמפילה: להסיר את ``"limit"`` מהתשובה, או להחזיר אותו רק כש-``truncated``.
    """
    coll = _SearchColl(rows=[_row(i) for i in range(2)])
    out = _search_backend(coll).search_notes(7, query="פתק", limit=5, is_admin=False)

    assert out["limit"] == 5
    assert coll.cursor.limited_to == out["limit"] + 1
    assert out["count"] == 2 and out["truncated"] is False


async def test_search_notes_answers_with_the_applied_limit_through_the_real_tool(monkeypatch):
    """דרך ``mcp.call_tool`` — הסכימה, ה-handler וה-backend האמיתיים, מעל אוסף מדומה.

    **``limit`` מעל התקרה אינו מסורב:** הקריאה מצליחה, ו-``limit`` בתשובה הוא התקרה. זה מה
    שתיאור הפרמטר מבטיח, ושלושת החלקים צריכים להסכים עליו: הסכימה לא דוחה (אין בה
    ``maximum``), ה-handler מצמיד, וה-backend מחזיר את מה שהשאילתה רצה איתו.
    ``test_the_search_limit_is_clamped_and_not_rejected`` קורא ל-handler ישירות, ולכן אינו
    רואה סכימה שמסרבת. ולצידו שלושת המסלולים האחרים: בלי ``limit`` — ברירת המחדל, בתוך
    הטווח — כמו שנשלח, ומתחת לרצפה — הרצפה.

    מוטציה שמפילה: ``Field(le=...)`` על הפרמטר (הקריאה עם התקרה ועוד עשר מסורבת); להסיר את
    ``"limit"`` מתשובת ה-backend; או שה-handler ידרוס אותו ב-``limit`` שהלקוח שלח, במקום הערך
    שה-backend רץ איתו.
    """
    import datetime as dt
    import json

    import mcp_server.server as srv
    from mcp_server.handlers import (
        DEFAULT_NOTE_SEARCH_RESULTS,
        MAX_NOTE_SEARCH_RESULTS,
        MIN_NOTE_SEARCH_RESULTS,
    )

    monkeypatch.setattr(srv, "current_user_id", lambda ctx=None: 7)
    start = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    # יותר פתקים תואמים מכל ``limit`` שנבדק, כדי שכל תשובה תהיה מלאה וחתוכה.
    rows = [
        _row(0, _id=f"r{i}", title=f"פתק {i}", updated_at=start + dt.timedelta(minutes=i))
        for i in range(MAX_NOTE_SEARCH_RESULTS + 10)
    ]
    coll = _SearchColl(rows=rows)
    mcp = srv.build_mcp(_search_backend(coll))

    for sent, expected in (
        ({}, DEFAULT_NOTE_SEARCH_RESULTS),
        ({"limit": 7}, 7),
        ({"limit": 0}, MIN_NOTE_SEARCH_RESULTS),
        ({"limit": MAX_NOTE_SEARCH_RESULTS + 10}, MAX_NOTE_SEARCH_RESULTS),
    ):
        (block,) = await mcp.call_tool("codekeeper_search_notes", {"query": "פתק", **sent})
        out = json.loads(block.text)

        assert out["ok"] is True, (sent, out)
        assert out["limit"] == expected, sent
        assert out["count"] == expected and out["truncated"] is True, sent
        assert coll.cursor.limited_to == expected + 1, sent


def test_search_returns_the_freshest_notes_first():
    coll = _SearchColl(rows=[_row(i) for i in range(3)])
    _search_backend(coll).search_notes(7, query="פתק", limit=10, is_admin=False)

    assert coll.cursor.sorted_by == ("updated_at", -1)


def test_every_hit_says_where_the_note_sits():
    """**האינווריאנטה:** שדות הזיהוי של פגיעה הם בדיוק הארגומנטים של כלי
    הרשימה המתאים — אחרת פגיעה היא מבוי סתום.
    """
    coll = _SearchColl(rows=[
        _row(0, file_name="a.md", file_id="f1"),
        _row(1, board_id="b1"),
        _row(2, repo_name="CodeBot", repo_path="a.py"),
    ])
    notes = _search_backend(coll).search_notes(7, query="פתק", limit=10, is_admin=False)["notes"]
    by_target = {n["target"]: n for n in notes}

    assert by_target["file"]["file_name"] == "a.md"
    assert by_target["board"]["board_id"] == "b1"
    assert by_target["repo"]["repo_name"] == "CodeBot"
    assert by_target["repo"]["repo_path"] == "a.py"


def test_a_hit_carries_no_content_and_no_preview():
    coll = _SearchColl(rows=[_row(0, board_id="b1", content="סוד")])
    note = _search_backend(coll).search_notes(7, query="פתק", limit=10, is_admin=False)["notes"][0]

    assert "content" not in note and "preview" not in note
    assert set(note) == {"id", "title", "target", "board_id", "updated_at"}


def test_one_malformed_row_does_not_kill_the_whole_result():
    """פתק legacy בלי יעד מסומן ``unknown`` — ולא מפיל את התוצאה."""
    coll = _SearchColl(rows=[_row(0), _row(1, board_id="b1")])
    notes = _search_backend(coll).search_notes(7, query="פתק", limit=10, is_admin=False)["notes"]

    assert {n["target"] for n in notes} == {"unknown", "board"}


# -- אינדקסים ------------------------------------------------------------

def _mcp_built_indexes():
    """מה ש-``_notes_coll`` באמת שולח ל-``create_index``."""
    built = []

    class _Coll:
        def create_index(self, keys, name=None):
            built.append((tuple(keys), name))

        def index_information(self):
            return {}

    from mcp_server.backend import ProductionBackend

    coll = _Coll()
    b = ProductionBackend.__new__(ProductionBackend)
    b._notes_idx_done = False
    _verified(b, _EnforcedIndex.BOARD_TITLE)   # אינדקס השם כבר מאומת — לא נבדק כאן
    b._raw_mongo = lambda: {"sticky_notes": coll}
    b._notes_coll()
    return {name: keys for keys, name in built}


def test_the_notes_collection_builds_the_query_indexes():
    """ה-MCP הוא כותב מלא של פתקים ובנה עד היום אינדקס אחד.

    **הרשימה אינה נמנית כאן במספר.** הגרסה הקודמת של הבדיקה נקראה
    ``builds_all_four`` ונעלה קבוצה בת ארבעה שמות — כלומר כל הוספה
    עתידית הייתה מפילה אותה על הסיבה הלא נכונה, ומי שמתקן מוחק שם במקום
    לבדוק. מה שנבדק כאן הוא שהאינדקסים שהפתקים נשענים עליהם נבנים, ושכל
    אחד מהם הוא בדיוק המפרט של הוובאפ (ראו הבדיקה הבאה).

    נופלת אם אחד מהם יוסר.
    """
    built = _mcp_built_indexes()

    assert "user_scope_idx" in built and "user_board_idx" in built
    assert built["user_repo_idx"] == (("user_id", 1), ("repo_name", 1), ("repo_path", 1))
    assert built["user_title_idx"] == (("user_id", 1), ("title", 1))
    # החיפוש ממיין ב-``updated_at`` יורד; בלי התחילית הזו מונגו בוחרת
    # ב-``updated_desc`` וסורקת את הפתקים של **כל** המשתמשים.
    assert built["user_updated_idx"] == (("user_id", 1), ("updated_at", -1))


def test_every_index_the_mcp_builds_matches_the_webapp_spec_exactly():
    """הצהרת ה"זהים בייט-לבייט" נבדקת, ולא רק נכתבת בהערה.

    ההערה ב-``_notes_coll`` אומרת שהמפרטים כאן זהים לאלה שבוובאפ, והסיבה
    קונקרטית: מונגו דוחה ב-code 85/86 אינדקס בשם קיים עם מפתחות אחרים,
    כלומר סטייה של תו אחד הופכת את הבוטסטראפ השני לכשל שקט **לצמיתות** —
    השם תפוס, המפתחות אחרים, ואף אחד מהצדדים לא יבנה אותו שוב.

    הקבוצה כאן נגזרת מ-``_QUERY_INDEX_SPECS`` ואינה מוקלדת שנית, כי רשימה
    שנייה היא בדיוק מה שהבדיקה באה למנוע. ה-MCP בונה **תת-קבוצה** (הוא
    אינו נוגע באינדקסים של מסלול הקבצים), ולכן הטענה היא הכלה עם זהות
    מפתחות, ולא שוויון.

    נופלת על סטייה של תו אחד בכל כיוון.
    """
    import pytest as _pytest

    _pytest.importorskip("flask")
    from webapp.sticky_notes_api import _QUERY_INDEX_SPECS

    webapp_specs = {name: tuple(tuple(k) for k in keys) for name, keys in _QUERY_INDEX_SPECS}
    built = _mcp_built_indexes()

    unknown = set(built) - set(webapp_specs)
    assert not unknown, f"אינדקס שה-MCP בונה ואינו במפרט הוובאפ: {sorted(unknown)}"
    for name, keys in built.items():
        assert keys == webapp_specs[name], (
            f"{name}: ה-MCP בונה {keys} והוובאפ מצהיר {webapp_specs[name]}"
        )


def test_one_failing_index_does_not_block_the_others():
    """בנייה best-effort: אינדקס שנכשל אינו מפיל כלי, ואינו בולע את השאר.

    נופלת אם ה-``try`` יעטוף את הלולאה כולה במקום כל איטרציה.
    """
    built = []

    class _Coll:
        def create_index(self, keys, name=None):
            if name == "user_board_idx":
                raise RuntimeError("boom")
            built.append(name)

        def index_information(self):
            return {}

    from mcp_server.backend import ProductionBackend

    b = ProductionBackend.__new__(ProductionBackend)
    b._notes_idx_done = False
    _verified(b, _EnforcedIndex.BOARD_TITLE)
    b._raw_mongo = lambda: {"sticky_notes": _Coll()}
    b._notes_coll()

    # **הקבוצה הצפויה נגזרת מריצה תקינה ואינה מוקלדת כאן.** רשימת שמות
    # קשיחה הייתה נשברת בכל הוספת אינדקס — על הסיבה הלא נכונה — ומי
    # שמתקן היה מוחק שם במקום לבדוק. מה שנבדק הוא התכונה עצמה: **כל** מה
    # שהקוד מנסה לבנות נבנה, חוץ מזה שנכשל.
    expected = set(_mcp_built_indexes()) - {"user_board_idx"}
    assert set(built) == expected
    assert expected, "רצפת בטיחות: קבוצה ריקה הייתה מספקת את הטענה בלי לבדוק דבר"


def test_the_two_title_indexes_retry_independently(monkeypatch):
    """**דגל משותף היה מדליק אכיפה שלא אומתה.**

    הצלחת אינדקס הלוח אינה ראיה להצלחת אינדקס הריפו, ולהפך. כאן אחד
    מצליח והשני נכשל — ומצבם חייב להיבדל.

    נופלת אם שניהם יחלקו ``_IndexGate`` אחד.
    """
    import sticky_notes_target

    clock = {"now": 100.0}
    coll = _IndexSpyColl()
    monkeypatch.setattr(sticky_notes_target, "ensure_title_index", lambda c: True)
    monkeypatch.setattr(sticky_notes_target, "ensure_repo_title_index", lambda c: False)

    b = _backend_with(coll, monkeypatch, clock)

    assert b._ensure_title_index(coll) is True
    assert b._ensure_repo_title_index(coll) is False
    gates = b.__dict__["_enforced_index_gates"]
    assert gates[_EnforcedIndex.BOARD_TITLE].ok is True
    assert gates[_EnforcedIndex.REPO_TITLE].ok is False
    # ...וההשהיה של הכושל אינה חוסמת את המוצלח, ולהפך
    assert b._ensure_title_index(coll) is True


def test_the_repo_title_index_is_not_built_on_every_read(monkeypatch):
    """ההבטחה ``duplicate_title`` נאמרת רק במסלול הכתיבה, ורק הוא משלם עליה.

    נופלת אם ``_ensure_repo_title_index`` תיקרא מ-``_notes_coll``.
    """
    calls = []

    class _Coll:
        def create_index(self, keys, name=None): pass
        def index_information(self): return {}

    from mcp_server.backend import ProductionBackend

    b = ProductionBackend.__new__(ProductionBackend)
    b._notes_idx_done = False
    _verified(b, _EnforcedIndex.BOARD_TITLE)
    b._raw_mongo = lambda: {"sticky_notes": _Coll()}
    b._ensure_repo_title_index = lambda coll: calls.append("repo") or True
    b._notes_coll()

    assert calls == []


def test_repo_note_creation_falls_back_to_a_code_check_without_the_index(monkeypatch):
    """בלי אינדקס מאומת, ``duplicate_title`` חייב להיאמר על סמך **בדיקה**.

    נופלת אם הגיבוי יוסר — ואז שם כפול נכתב בשקט על אותו קובץ.
    """
    coll = _IndexSpyColl()
    coll.inserted.append({"user_id": 7, "repo_name": "CodeBot",
                          "repo_path": "a.py", "title": "שם"})
    b = _repo_backend(_RepoDB(coll), monkeypatch)
    b._ensure_repo_title_index = lambda c: False   # האינדקס לא אומת

    res = b.create_repo_note(7, repo_name="CodeBot", repo_path="a.py",
                             content="שלום", color="#FFFFCC", mode="surface", title="שם")

    assert res == {"ok": False, "error": "duplicate_title"}
    assert len(coll.inserted) == 1   # לא נכתב פתק שני


def test_a_legacy_file_hit_gets_its_navigation_field_filled_in():
    """**פגיעה בלי ``file_name`` היא מבוי סתום.**

    ``codekeeper_list_notes`` מקבל ``file_name`` בלבד, ופתק שנשמר לפני
    שהשדה היה קיים נושא ``file_id`` בלבד. בלי המילוי הסוכן רואה שהפתק
    קיים ואין לו דרך לקרוא אותו — כלומר האינווריאנטה המתועדת שקרית.

    נופלת אם ``_backfill_file_names`` יוסר.
    """
    coll = _SearchColl(rows=[_row(0, file_id="6a8cfe7e35f97a799c443650")])
    b = _search_backend(coll)
    b._raw_mongo = lambda: {
        "sticky_notes": coll,
        "code_snippets": _SnippetColl([
            {"_id": "6a8cfe7e35f97a799c443650", "file_name": "old.py"},
        ]),
    }

    note = b.search_notes(7, query="פתק", limit=10, is_admin=False)["notes"][0]

    assert note["file_name"] == "old.py"
    assert note["file_id"] == "6a8cfe7e35f97a799c443650"


def test_the_backfill_is_one_query_not_one_per_hit():
    """N+1 על מסלול חיפוש הוא בדיוק מה ש-Smart Projection נועד למנוע.

    נופלת אם המילוי יהפוך ללולאת ``find_one``.
    """
    ids = [f"6a8cfe7e35f97a799c44365{i}" for i in range(5)]
    coll = _SearchColl(rows=[_row(i, file_id=fid) for i, fid in enumerate(ids)])
    snips = _SnippetColl([{"_id": i, "file_name": f"f{n}.py"} for n, i in enumerate(ids)])
    b = _search_backend(coll)
    b._raw_mongo = lambda: {"sticky_notes": coll, "code_snippets": snips}

    b.search_notes(7, query="פתק", limit=10, is_admin=False)

    assert len(snips.queries) == 1
    assert {str(o) for o in snips.queries[0]["_id"]["$in"]} == set(ids)
    assert snips.queries[0]["user_id"] == 7          # לא שולפים קבצים של אחרים


def test_the_backfill_does_not_run_when_nothing_is_missing():
    """פתק מודרני נושא ``file_name``, ואז אין שאילתה נוספת בכלל."""
    coll = _SearchColl(rows=[_row(0, file_id="f1", file_name="a.md")])
    snips = _SnippetColl([])
    b = _search_backend(coll)
    b._raw_mongo = lambda: {"sticky_notes": coll, "code_snippets": snips}

    b.search_notes(7, query="פתק", limit=10, is_admin=False)

    assert snips.queries == []


def test_a_failed_backfill_degrades_and_does_not_kill_the_search():
    """הפגיעה נשארת עם ``file_id`` בלבד — בדיוק כפי שהייתה בלעדי המילוי."""
    class _Boom:
        queries: list = []

        def find(self, *a, **k):
            raise RuntimeError("db down")

    coll = _SearchColl(rows=[_row(0, file_id="6a8cfe7e35f97a799c443650")])
    b = _search_backend(coll)
    b._raw_mongo = lambda: {"sticky_notes": coll, "code_snippets": _Boom()}

    out = b.search_notes(7, query="פתק", limit=10, is_admin=False)

    assert out["ok"] is True and out["count"] == 1
    assert "file_name" not in out["notes"][0]


def test_every_note_on_the_same_legacy_file_gets_the_name():
    """**כמה פתקים על אותו קובץ הם המקרה הרגיל, לא הקצה.**

    מילון ``{file_id: row}`` היה שומר רק את הפתק האחרון ומשאיר את כל
    השאר בלי נתיב ניווט — אותו מבוי סתום שהמילוי נועד לסגור, רק בשקט
    יותר: השאילתה כן נשלחה, והתוצאה כן חזרה, אבל רק אחת מהשורות התמלאה.

    נופלת אם המיפוי יחזור להיות שורה-אחת-למזהה.
    """
    fid = "6a8cfe7e35f97a799c443650"
    coll = _SearchColl(rows=[_row(0, file_id=fid), _row(1, file_id=fid), _row(2, file_id=fid)])
    b = _search_backend(coll)
    b._raw_mongo = lambda: {
        "sticky_notes": coll,
        "code_snippets": _SnippetColl([{"_id": fid, "file_name": "old.py"}]),
    }

    notes = b.search_notes(7, query="פתק", limit=10, is_admin=False)["notes"]

    assert len(notes) == 3
    assert [n.get("file_name") for n in notes] == ["old.py"] * 3


# -- קריאת פתק בודד, גרסה נוכחית, ורשימה בלי גוף — backend על סטאבים --------
#
# ``get_note`` הוא הקריאה-לפי-מזהה היחידה של פתק (משותפת ל-``note_str_replace``
# ולכלי ``codekeeper_get_note``), ולכן מה שנבדק כאן הוא מה שהיא באמת שואלת
# את המסד ומה היא מחזירה ממנו: הבעלות במסנן, הגוף המאוחסן לצד המפוענח,
# היעד, והמספר שהצילום הבא ייקח.

import pytest  # noqa: E402

from mcp_server.backend import (  # noqa: E402
    NOTES_LIST_LIMIT,
    _as_note_summary,
    _lean_notes_pipeline,
)

_NOTE_OID = "6a8cfe7e35f97a799c443651"


def _oid(text):
    from bson import ObjectId

    return ObjectId(text)


def _matches(doc, query):
    """התאמה מספיקה לשאילתות הפתק: שוויון, ``$or`` של שאילתת הקובץ, ו-``$in``."""
    for key, want in query.items():
        if key == "$or":
            if not any(_matches(doc, clause) for clause in want):
                return False
        elif isinstance(want, dict):
            if "$in" in want and doc.get(key) not in want["$in"]:
                return False
        elif doc.get(key) != want:
            return False
    return True


class _NoteColl(_IndexSpyColl):
    """``sticky_notes`` מזויף שמבין גם ``find_one_and_update`` ו-``aggregate`` — כדי
    לסגור מסלול עריכה שלם ואת המסלול הרזה.

    ``find_one`` יורש את ההתאמה של ``_IndexSpyColl`` (כל מפתח שאינו מילון
    מושווה למסמך), ולכן ``user_id`` ו-``content`` במסנן באמת מסננים.
    ``find`` מבין גם את ``$or`` של שאילתת הקובץ (``_notes_scope_filter``).

    ``aggregate`` **אינו מפרש את הצינור** — הוא מקליט אותו ומחזיר את מה
    שהצינור הרזה אמור להחזיר (בתי UTF-8 לגוף מחרוזתי, ``None`` לאחר).
    הצורה עצמה מעוגנת בטסט על :func:`_lean_notes_pipeline`, והמשמעות מול
    מנוע אמיתי ב-``tests/test_note_boards_mongo.py``.
    """

    def __init__(self):
        super().__init__()
        self.pipelines = []

    def find(self, query, projection=None):
        return _Cursor([d for d in self.inserted if _matches(d, query)])

    def aggregate(self, pipeline):
        self.pipelines.append(pipeline)
        match = pipeline[0]["$match"]
        rows = []
        for d in self.inserted:
            if not _matches(d, match):
                continue
            body = d.get("content")
            rows.append({
                "_id": d.get("_id"), "title": d.get("title"), "color": d.get("color"),
                "updated_at": d.get("updated_at"), "created_at": d.get("created_at"),
                "content_bytes": len(body.encode("utf-8")) if isinstance(body, str) else None,
            })
        rows.sort(key=lambda r: r.get("created_at"))
        return iter(rows[: pipeline[-1]["$limit"]])

    def find_one_and_update(self, filt, update, projection=None, sort=None, upsert=False,
                            return_document=False, **_kw):
        """בצורה של pymongo (4.15.3, ``synchronous/collection.py``): ``None`` כשאין
        התאמה, המסמך **לפני** העדכון כברירת מחדל, וזה שאחריו עם
        ``ReturnDocument.AFTER`` (``True``). עותק, כמו מסמך שחזר מהמסד."""
        assert not upsert and sort is None and projection is None, "לא בשימוש בפתקים"
        for doc in self.inserted:
            if _matches(doc, filt):
                before = dict(doc)
                doc.update(update.get("$set", {}))
                return dict(doc) if return_document else before
        return None


class _MovingNoteColl(_NoteColl):
    """פתק ש**זז** בין קריאות: כתיבה מקבילה שנוחתת לפני הקריאה ה-``n``.

    ``writes`` הוא רצף של מילונים; הפריט ה-``n`` מוחל על המסמך **לפני**
    ``find_one`` ה-``n`` — כלומר הקורא רואה גוף אחד, ההיסטוריה נקראת,
    והקריאה החוזרת רואה גוף אחר. ``None`` ברצף פירושו "לפני הקריאה הזו לא
    קרה כלום". ``find_one`` מחזיר עותק, כדי שהכתיבה הבאה לא תשנה את מה
    שהקורא כבר מחזיק ביד — כמו מסמך שחזר מהמסד.
    """

    def __init__(self, writes):
        super().__init__()
        self.writes = list(writes)
        self.reads = 0

    def find_one(self, query, projection=None):
        if self.writes:
            write = self.writes.pop(0)
            if write:
                for doc in self.inserted:
                    doc.update(write)
        self.reads += 1
        row = super().find_one(query, projection)
        return dict(row) if row else row


class _VanishingColl(_NoteColl):
    """הפתק קיים בקריאה הראשונה ונעלם אחריה — מחיקה מקבילה (הוובאפ) שנוחתת
    בין קריאת הגוף לקריאה החוזרת של הקריאה התחומה."""

    def __init__(self):
        super().__init__()
        self.reads = 0

    def find_one(self, query, projection=None):
        self.reads += 1
        return super().find_one(query, projection) if self.reads == 1 else None


class _VersionsColl:
    """``sticky_note_versions`` מזויף: ``find_one`` עם ``sort``, הכנסה, אישור צילום (``update_one`` עם
    ``$unset``), וגיזום.

    **``$ne`` מפורש, כמו במונגו** — הגיזום סופר ומוחק רק צילומים שאושרו (``pending: {"$ne": True}``,
    ``ProductionBackend._prune_note_versions``), ודמה שמתעלמת מהתנאי הייתה סופרת גם צילום ממתין, כלומר
    בודקת התנהגות אחרת מזו שבייצור. ``$lt`` של הגיזום מטופל ב-``delete_many``. אופרטור אחר אינו נתמך
    כאן, והתנאי שלו מתעלם — הקוד שנבדק כאן אינו שולח כזה.
    """

    def __init__(self):
        self.rows = []

    @staticmethod
    def _matches(row, query):
        for k, v in query.items():
            if isinstance(v, dict):
                if "$ne" in v and row.get(k) == v["$ne"]:
                    return False
            elif row.get(k) != v:
                return False
        return True

    def _matching(self, query):
        return [r for r in self.rows if self._matches(r, query)]

    def update_one(self, query, update):
        for r in self.rows:
            if self._matches(r, query):
                for field in update.get("$unset", {}):
                    r.pop(field, None)
                return

    def find_one(self, query, projection=None, sort=None):
        rows = self._matching(query)
        if sort:
            key, direction = sort[0]
            rows.sort(key=lambda r: r.get(key), reverse=direction < 0)
        return rows[0] if rows else None

    def insert_one(self, doc):
        self.rows.append(dict(doc))

    def find(self, query, projection=None):
        return _Cursor(self._matching(query))

    def delete_many(self, query):
        floor = query.get("version", {}).get("$lt")
        rest = {k: v for k, v in query.items() if k != "version"}
        self.rows = [
            r for r in self.rows
            if not (self._matches(r, rest) and floor is not None and r.get("version") < floor)
        ]

    def delete_one(self, query):
        self.rows = [r for r in self.rows if not all(r.get(k) == v for k, v in query.items())]


class _BoardColl:
    """``note_boards`` מזויף — לוח אחד, של משתמש אחד."""

    def __init__(self, board):
        self.board = board

    def find_one(self, query, projection=None):
        ok = all(self.board.get(k) == v for k, v in query.items() if not isinstance(v, dict))
        return dict(self.board) if ok else None


class _NoThreadsColl:
    """``note_threads`` ריק: פתק בלי שרשורי תגובות. ``get_note`` קורא בו אחרי הפתק, והרשימה
    הרזה סופרת בו ``open_threads`` — שני המסלולים רואים כאן "אין שרשורים"."""

    class _Cursor(list):
        def sort(self, *args, **kwargs):
            return self

    def find(self, query, projection=None):
        return self._Cursor()

    def aggregate(self, pipeline):
        return iter(())


class _NoteDb:
    """ידית מסד מזויפת לכל האוספים שמסלול הפתק הבודד נוגע בהם."""

    def __init__(self, notes, versions=None, snippets=(), board=None):
        self.notes = notes
        self.versions = versions if versions is not None else _VersionsColl()
        self.snippets = _SnippetColl(snippets)
        self.boards = _BoardColl(board) if board is not None else None
        self.threads = _NoThreadsColl()

    def __getitem__(self, name):
        return {
            "sticky_notes": self.notes,
            "sticky_note_versions": self.versions,
            "code_snippets": self.snippets,
            "note_boards": self.boards,
            "note_threads": self.threads,
        }[name]


def _note_backend(db):
    from mcp_server.backend import ProductionBackend

    b = ProductionBackend.__new__(ProductionBackend)
    b._notes_idx_done = True
    # שני האינדקסים מאומתים ← בלי מסלול הגיבוי, ובלי שהצילום יסרב.
    _verified(b, _EnforcedIndex.BOARD_TITLE, _EnforcedIndex.NOTE_VERSIONS)
    b._raw_mongo = lambda: db
    return b


def _stored_note(content, **fields):
    import datetime as dt

    doc = {
        "_id": _oid(_NOTE_OID),
        "user_id": 7,
        "content": content,
        "color": "yellow",
        "updated_at": dt.datetime(2026, 9, 22, tzinfo=dt.timezone.utc),
        "created_at": dt.datetime(2026, 9, 21, tzinfo=dt.timezone.utc),
    }
    doc.update(fields)
    return doc


def test_as_note_summary_carries_identity_colour_size_and_time_only():
    """הצורה של ``include_content=false``: מזהה, כותרת, צבע, גודל, מועד — ותו לא.

    הגודל **מגיע מהשורה** שהצינור הרזה החזיר (המסד מדד אותו ב-``$strLenBytes``)
    ואינו נמדד כאן — ואם השורה נושאת ``content`` (מי שהעביר מסמך מלא בטעות),
    הוא אינו נמדד ואינו דולף.
    """
    import datetime as dt

    out = _as_note_summary({
        "_id": "OID", "content_bytes": 8, "content": "שלום", "color": "yellow", "board_id": "b",
        "updated_at": dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc),
        "created_at": dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc),
        "position_x": 120,
    })

    assert set(out) == {
        "id", "title", "color", "color_id", "content_bytes", "updated_at", "open_threads",
    }
    # השמות והסדר — ``LEAN_NOTE_FIELDS``, המקור שתיאורי הכלים נגזרים ממנו:
    # שדה שיתווסף לשורה בלי להתווסף לרשימה נופל כאן, ולא מגיע לסוכן חסר.
    from mcp_server.backend import LEAN_NOTE_FIELDS

    assert tuple(out) == LEAN_NOTE_FIELDS
    assert out["content_bytes"] == 8
    # ``open_threads`` מוצמד לשורה בשאילתה אחת לכל הרשימה, ולא נספר כאן; שורה בלעדיו
    # היא "לא ידוע" — ``None``, ולא אפס.
    assert out["open_threads"] is None
    assert out["title"] is None
    assert (out["color"], out["color_id"]) == ("#ffffcc", "yellow")
    assert out["updated_at"].startswith("2026-01-02")


def test_a_row_without_a_measured_size_reports_unknown_not_a_second_measurement():
    """אין מדידה שנייה בפייתון: שורה בלי ``content_bytes`` היא "לא ידוע" —
    גם כשיש בה ``content`` שאפשר היה למדוד. עותק שני של הכלל היה נסחף."""
    assert _as_note_summary({"_id": "x", "content": "שלום"})["content_bytes"] is None
    assert _as_note_summary({"_id": "x"})["content_bytes"] is None


def test_include_content_reaches_both_backends_and_only_an_explicit_false_drops_the_body():
    """הפרמטר תוספתי: ברירת המחדל וכל ערך שאינו ``False`` ממש שומרים על
    ההתנהגות הישנה; רק ``False`` מפורש מוריד את הגוף."""
    for handler, be, kw in (
        (handlers.list_notes, _NotesBackend(), {"file_name": "x.md"}),
        (_h.list_board_notes, _BoardsBackend(), {"board_id": _VALID_BOARD}),
    ):
        handler(be, 7, **kw)
        assert be.include_content is True
        handler(be, 7, include_content=False, **kw)
        assert be.include_content is False
        handler(be, 7, include_content=None, **kw)
        assert be.include_content is True


def test_the_lean_pipeline_leaves_the_body_in_the_database_and_measures_bytes_there(monkeypatch):
    """הצורה של הצינור הרזה, שלב-שלב — כי סטאב אינו מריץ אותו.

    - ``$match`` ראשון, עם השאילתה כפי שהיא.
    - ``$project`` **לפני** ``$sort``: הגוף אינו נגרר דרך המיון (R8 §2), ואינו
      ברשימת השדות — הוא אינו יוצא מהמסד בכלל.
    - ``content_bytes`` נמדד ב-``$strLenBytes`` — בתים, לא ``$strLenCP``
      (תווים): בפתק עברי ההפרש הוא פי שניים, וזו היחידה של
      ``OUTPUT_BYTE_BUDGET``. השמירה מפני גוף שאינו מחרוזת היא ``$type``,
      כי ``$strLenBytes`` על מספר או ``null`` מפיל את השאילתה כולה.
    - ``$sort`` ואחריו ``$limit`` צמודים, בתקרה של כל כלי הרשימה.

    נופל על ``$strLenCP``, על ``content: 1`` בהיטלה, על מיון לפני היטלה,
    ועל תקרה שנכתבה כמספר במקום מהקבוע — הקבוע מוזז כאן כדי שמספר
    שהועתק ממנו (``500``) לא יעבור במקרה.
    """
    import mcp_server.backend as backend_mod

    monkeypatch.setattr(backend_mod, "NOTES_LIST_LIMIT", NOTES_LIST_LIMIT + 1)
    query = {"user_id": 7, "board_id": "b"}

    stages = _lean_notes_pipeline(query)

    assert [next(iter(s)) for s in stages] == ["$match", "$project", "$sort", "$limit"]
    assert stages[0]["$match"] == query
    project = stages[1]["$project"]
    assert "content" not in project
    assert {"title", "color", "updated_at", "created_at"} <= set(project)
    size = project["content_bytes"]
    assert size == {
        "$cond": [
            {"$eq": [{"$type": "$content"}, "string"]},
            {"$strLenBytes": "$content"},
            None,
        ]
    }
    assert "$strLenCP" not in str(size)
    assert stages[2]["$sort"] == {"created_at": 1}
    assert stages[3]["$limit"] == NOTES_LIST_LIMIT + 1


def test_a_lean_board_listing_runs_the_lean_pipeline_and_drops_the_bodies():
    """``include_content=False`` על ``ProductionBackend``: אותה שאילתה, אותו
    ``count`` ואותו לוח — אבל דרך ``aggregate`` עם הצינור הרזה, ולא דרך
    ``find`` שמושך גופים כדי לזרוק אותם."""
    from sticky_notes_target import board_notes_filter

    board = {"_id": _oid(_VALID_BOARD), "user_id": 7, "name": "לוח"}
    coll = _NoteColl()
    coll.inserted.append(_stored_note("שלום עולם", board_id=_VALID_BOARD))
    coll.inserted.append({**_stored_note("second", board_id=_VALID_BOARD), "_id": _oid("c" * 24)})
    b = _note_backend(_NoteDb(coll, board=board))

    full = b.list_board_notes(7, board_id=_VALID_BOARD)
    lean = b.list_board_notes(7, board_id=_VALID_BOARD, include_content=False)

    assert full["count"] == lean["count"] == 2
    assert (lean["board_id"], lean["board_name"]) == (_VALID_BOARD, "לוח")
    assert [n["content"] for n in full["notes"]] == ["שלום עולם", "second"]
    assert all("content" not in n for n in lean["notes"])
    assert [n["content_bytes"] for n in lean["notes"]] == [
        len("שלום עולם".encode("utf-8")), len("second"),
    ]
    assert [n["id"] for n in lean["notes"]] == [n["id"] for n in full["notes"]]
    # המסלול המלא לא נגע ב-``aggregate``; הרזה שלח בדיוק את הצינור הרזה.
    assert coll.pipelines == [_lean_notes_pipeline(board_notes_filter(7, _VALID_BOARD))]
    # ואין שרשורים על הפתקים — אפס ידוע, ולא ``None``; רק הרזה נושא את השדה.
    assert [n["open_threads"] for n in lean["notes"]] == [0, 0]
    assert all("open_threads" not in n for n in full["notes"])


def test_a_lean_file_listing_runs_the_lean_pipeline_and_drops_the_bodies():
    from sticky_notes_scope import make_scope_id

    coll = _NoteColl()
    coll.inserted.append(_stored_note("גוף", scope_id=make_scope_id(7, "x.md"), file_name="x.md"))
    b = _note_backend(_NoteDb(coll))

    full = b.list_notes(7, file_name="x.md")
    lean = b.list_notes(7, file_name="x.md", include_content=False)

    assert full["count"] == lean["count"] == 1
    assert full["notes"][0]["content"] == "גוף"
    assert "content" not in lean["notes"][0]
    assert lean["notes"][0]["content_bytes"] == len("גוף".encode("utf-8"))
    assert len(coll.pipelines) == 1
    assert coll.pipelines[0][0]["$match"]["user_id"] == 7


def test_get_note_scopes_the_lookup_to_the_owner_inside_the_filter():
    """הבעלות יושבת **במסנן**, ולכן פתק של מישהו אחר הוא ``not_found`` —
    אותה תשובה כמו למזהה שאינו קיים. נופל אם ``user_id`` יורד מהמסנן."""
    coll = _NoteColl()
    coll.inserted.append(_stored_note("mine", board_id=_VALID_BOARD))
    b = _note_backend(_NoteDb(coll))

    assert b.get_note(8, note_id=_NOTE_OID) == {"ok": False, "error": "not_found"}
    assert b.get_note(7, note_id=_NOTE_OID)["ok"] is True
    assert all(q.get("user_id") in (7, 8) for q in coll.find_calls)


def test_get_note_returns_the_body_as_stored_with_its_hash_and_the_target():
    """הגוף כמו שהוא שמור, ו-``note.content_sha256`` שלו — בלי ``stored_content``.

    עד אוקטובר 2026 ``note.content`` עבר ``html.unescape`` ב-``_as_note``, והגוף
    האמיתי חזר בשדה נפרד, ``stored_content``. ``&amp;copy=`` הוא URL שהפענוח היה
    הופך ל-``©=``.
    """
    import hashlib

    stored = 'a &quot;b&quot; ?x=1&amp;copy=2'
    coll = _NoteColl()
    coll.inserted.append(_stored_note(stored, board_id=_VALID_BOARD))
    b = _note_backend(_NoteDb(coll))

    res = b.get_note(7, note_id=_NOTE_OID)

    assert res["note"]["content"] == stored
    assert res["note"]["content_sha256"] == hashlib.sha256(stored.encode("utf-8")).hexdigest()
    assert "stored_content" not in res
    assert (res["target"], res["board_id"]) == ("board", _VALID_BOARD)
    assert "file_name" not in res and "repo_name" not in res


def test_get_note_names_a_repo_target_by_both_halves():
    coll = _NoteColl()
    coll.inserted.append(_stored_note("x", repo_name="CodeBot", repo_path="a.py"))
    b = _note_backend(_NoteDb(coll))

    res = b.get_note(7, note_id=_NOTE_OID)

    assert (res["target"], res["repo_name"], res["repo_path"]) == ("repo", "CodeBot", "a.py")


def test_get_note_fills_in_the_file_name_of_a_legacy_note():
    """פתק קובץ ישן נושא ``file_id`` בלבד; בלי ``file_name`` היעד היה מבוי
    סתום — אותו מילוי שהחיפוש עושה, ובאותה שאילתה אחת."""
    fid = "6a8cfe7e35f97a799c443650"
    coll = _NoteColl()
    coll.inserted.append(_stored_note("x", file_id=fid))
    db = _NoteDb(coll, snippets=[{"_id": fid, "file_name": "old.py"}])
    b = _note_backend(db)

    res = b.get_note(7, note_id=_NOTE_OID)

    assert (res["target"], res["file_name"], res["file_id"]) == ("file", "old.py", fid)
    assert len(db.snippets.queries) == 1


def _version(b, note_id=_NOTE_OID):
    return b.get_note(7, note_id=note_id, with_version=True)["version"]


def test_the_version_is_the_number_the_next_overwrite_gives_the_body():
    """**האינווריאנטה שהופכת את המספר לשימושי:** ``version`` שחוזר עכשיו הוא
    בדיוק המספר שבו ``get_note_version`` יחזיר את הגוף הזה אחרי הדריסה
    הבאה — דרך ``update_note`` האמיתי, שמצלם ואז דורס.

    הצילום והמספור חולקים את ``_newest_snapshot``/``_number_after``; הטסט
    נופל אם אחד מהם יקבל עותק משלו שיסחף (למשל ``max`` במקום ``max + 1``
    בצד הקריאה).
    """
    coll = _NoteColl()
    coll.inserted.append(_stored_note("v1", board_id=_VALID_BOARD))
    db = _NoteDb(coll)
    b = _note_backend(db)

    assert _version(b) == 1

    assert b.update_note(7, note_id=_NOTE_OID, fields={"content": "v2"})["ok"] is True
    assert b.get_note_version(7, note_id=_NOTE_OID, version=1)["content"] == "v1"
    assert _version(b) == 2

    assert b.update_note(7, note_id=_NOTE_OID, fields={"content": "v3"})["ok"] is True
    assert b.get_note_version(7, note_id=_NOTE_OID, version=2)["content"] == "v2"
    assert _version(b) == 3


def test_a_body_the_history_already_holds_is_numbered_by_that_snapshot():
    """החלון שבין הצילום לדריסה: ``update_note`` כותב את הצילום **לפני**
    שהוא דורס, ולכן קורא שנכנס בין השניים רואה בהיסטוריה את הגוף הנוכחי
    כבר במספר N. המספר הישר לגוף הזה הוא N — הוא כבר ניתן לקריאה שם —
    ולא N+1, שהוא המספר של הגוף שעומד להחליף אותו.

    נופל אם ``_version_of_body`` יחזור ל"החדשה ביותר ועוד אחת" בלי להשוות
    את התוכן.
    """
    coll = _NoteColl()
    coll.inserted.append(_stored_note("current", board_id=_VALID_BOARD))
    db = _NoteDb(coll)
    db.versions.insert_one({"user_id": 7, "note_id": _NOTE_OID, "version": 4, "content": "older"})
    b = _note_backend(db)
    assert _version(b) == 5  # הגוף הנוכחי עוד לא צולם

    db.versions.insert_one({"user_id": 7, "note_id": _NOTE_OID, "version": 5, "content": "current"})

    assert _version(b) == 5  # צולם, טרם נדרס — כבר ניתן לקריאה כ-5


def test_an_empty_body_has_no_version_because_it_is_never_snapshotted():
    """``_snapshot_note`` מדלג על גוף ריק; מספר שההיסטוריה לעולם לא תיתן הוא
    הבטחה ריקה, ולכן ``None`` (נתפס בסקירה של #3456). אותו כלל,
    ``_snapshot_worthy``, משרת את הצילום ואת המספור — נופל אם יתפצלו."""
    coll = _NoteColl()
    coll.inserted.append(_stored_note("", board_id=_VALID_BOARD))
    b = _note_backend(_NoteDb(coll))

    res = b.get_note(7, note_id=_NOTE_OID, with_version=True)

    assert res["ok"] is True and res["version"] is None
    assert b._snapshot_note(7, coll.inserted[0]) == (True, None)


def test_the_version_survives_pruning_because_the_newest_is_never_pruned():
    """הגיזום מוחק את הישנות ומשאיר את החדשות; המספר נגזר מהחדשה ביותר,
    ולכן אינו זז כשההיסטוריה מתקצרת."""
    from mcp_server.backend import ProductionBackend

    coll = _NoteColl()
    coll.inserted.append(_stored_note("body", board_id=_VALID_BOARD))
    db = _NoteDb(coll)
    b = _note_backend(db)
    retention = int(ProductionBackend.NOTE_VERSION_RETENTION)
    for n in range(1, retention + 6):
        db.versions.insert_one({"user_id": 7, "note_id": _NOTE_OID, "version": n, "content": "x"})

    b._prune_note_versions(7, _NOTE_OID)

    assert len(db.versions.rows) == retention
    assert _version(b) == retention + 6


def test_the_body_and_the_version_describe_the_same_moment():
    """**הגוף והגרסה נקראים תחומים.** כתיבה שנוחתת בין קריאת הגוף לקריאת
    ההיסטוריה משנה את הפתק; הקריאה החוזרת רואה זאת, קוראת שוב, ומחזירה את
    הגוף **החדש** עם המספר שלו — לא את הישן עם מספר של אחר (נתפס בסקירה של
    #3456). נופל אם הקריאה החוזרת תוסר: אז חוזר ``old``.
    """
    coll = _MovingNoteColl(writes=[
        None,                                             # R1: קוראים ``old``
        {"content": "new", "write_id": "w2", "updated_at": "t2"},  # נוחת לפני R3
    ])
    coll.inserted.append({**_stored_note("old", board_id=_VALID_BOARD), "write_id": "w1"})
    b = _note_backend(_NoteDb(coll))

    res = b.get_note(7, note_id=_NOTE_OID, with_version=True)

    assert res["ok"] is True
    assert res["note"]["content"] == "new"
    assert res["version"] == 1
    assert coll.reads == 3  # R1 (old) ← R3 (זז: new) ← R3' (יציב: new)


def test_a_note_that_keeps_moving_is_a_conflict_not_a_guess():
    """שלוש קריאות שבכולן הפתק זז — מישהו כותב בו ברצף — מחזירות ``conflict``
    עם רמז, ולא זוג גוף-גרסה שאולי אינו תואם."""
    from mcp_server.backend import ProductionBackend

    retries = int(ProductionBackend._CONSISTENT_READ_RETRIES)
    coll = _MovingNoteColl(writes=[
        {"content": f"v{i}", "write_id": f"w{i}", "updated_at": f"t{i}"}
        for i in range(1, retries + 2)          # כתיבה לפני כל אחת מהקריאות
    ])
    coll.inserted.append({**_stored_note("v0", board_id=_VALID_BOARD), "write_id": "w0"})
    b = _note_backend(_NoteDb(coll))

    res = b.get_note(7, note_id=_NOTE_OID, with_version=True)

    assert res["ok"] is False and res["error"] == "conflict"
    assert "read it again" in res["hint"]
    assert "note" not in res
    assert coll.reads == 1 + retries  # הקריאה הראשונה, ואחריה קריאה חוזרת לכל ניסיון
    assert coll.writes == []          # כל הכתיבות נצרכו — הפתק זז לפני כל קריאה


def test_a_note_deleted_between_the_two_reads_is_not_found_and_stops_retrying():
    """הפתק נמחק אחרי שהגוף נקרא ולפני הקריאה החוזרת — ``not_found``, בלי
    חריגה ובלי זוג ישן, ובלי ניסיון חוזר על פתק שכבר איננו.

    נופלת בשתי הרגרסיות של הענף: החזרת הגוף מהקריאה הראשונה (``again = row``),
    ומחיקת הענף כולו — אז ``row`` הופך ל-``None`` והסיבוב הבא זורק חריגה.
    """
    coll = _VanishingColl()
    coll.inserted.append(_stored_note("שלום", board_id=_VALID_BOARD))
    b = _note_backend(_NoteDb(coll))

    res = b.get_note(7, note_id=_NOTE_OID, with_version=True)

    assert res == {"ok": False, "error": "not_found"}
    assert coll.reads == 2  # הקריאה הראשונה, והקריאה החוזרת שגילתה את המחיקה


def test_without_the_version_the_read_is_a_single_query():
    """``note_str_replace`` קורא בלי ``with_version`` — ואז אין קריאה חוזרת
    ואין קריאת היסטוריה: קריאה אחת, כמו לפני."""
    coll = _MovingNoteColl(writes=[])
    coll.inserted.append(_stored_note("body", board_id=_VALID_BOARD))
    db = _NoteDb(coll)
    b = _note_backend(db)

    res = b.get_note(7, note_id=_NOTE_OID)

    assert res["ok"] is True and "version" not in res
    assert coll.reads == 1


def test_an_uppercase_id_still_finds_the_history_it_belongs_to():
    """``sticky_note_versions.note_id`` הוא ``str(ObjectId)`` — תמיד קטן.
    ההיסטוריה נשאלת לפי המזהה הקנוני, לא לפי מה שהקורא הקליד."""
    coll = _NoteColl()
    coll.inserted.append(_stored_note("body", board_id=_VALID_BOARD))
    db = _NoteDb(coll)
    db.versions.insert_one({"user_id": 7, "note_id": _NOTE_OID, "version": 3, "content": "older"})
    b = _note_backend(db)

    assert _version(b, note_id=_NOTE_OID.upper()) == 4


def test_repo_path_orphaned_is_true_only_on_an_explicit_missing_file(monkeypatch):
    """אותו כלל שלושת-המצבים של ``list_repo_notes``, עכשיו במקום אחד ששניהם קוראים."""
    coll = _IndexSpyColl()

    present = _repo_backend(_RepoDB(coll), monkeypatch)
    missing = _repo_backend(_RepoDB(coll, files=()), monkeypatch)
    unknown = _repo_backend(_RepoDB(coll, files_fail=True), monkeypatch)

    assert present.repo_path_orphaned(repo_name="CodeBot", repo_path="a.py") is False
    assert missing.repo_path_orphaned(repo_name="CodeBot", repo_path="a.py") is True
    assert unknown.repo_path_orphaned(repo_name="CodeBot", repo_path="a.py") is False


def test_the_read_edit_loop_keeps_entities_exactly_as_typed():
    """פתק שגופו מכיל ישויות HTML, כמו שהמשתמש הקליד אותן, עובר את כל הלולאה בלי פענוח.

    ``get_note`` מחזיר את הגוף כמו שהוא שמור. ``note_str_replace`` עם ``old_string``
    שהועתק ממנו מצליח, ``new_string`` נכתב כמו שנשלח, והחלק שאיש לא נגע בו נשאר
    כמו שהיה — כל זה נקרא מהאוסף, לא מערך ההחזרה. הגרסה הקודמת בהיסטוריה זהה
    בית-בית לגוף שדווח כגרסה 1.

    עד אוקטובר 2026 גם ``old_string`` וגם ``new_string`` פוענחו, ``"hi"`` תפס את
    ``&quot;hi&quot;``, והגוף כולו נכתב בחזרה מפוענח — גם ``a &lt; b`` שאיש לא ביקש
    לשנות הפך ל-``a < b``.
    """
    import hashlib

    stored = 'say &quot;hi&quot; — keep: a &lt; b'
    coll = _NoteColl()
    coll.inserted.append(_stored_note(stored, board_id=_VALID_BOARD))
    db = _NoteDb(coll)
    b = _note_backend(db)

    before = handlers.get_note(b, 7, note_id=_NOTE_OID, is_admin=False)
    assert before["note"]["content"] == stored
    assert before["version"] == 1

    decoded = handlers.note_str_replace(b, 7, note_id=_NOTE_OID, old_string='"hi"', new_string='"bye"')
    assert decoded == {"ok": False, "error": "no_match"}
    assert coll.inserted[0]["content"] == stored

    res = handlers.note_str_replace(
        b, 7, note_id=_NOTE_OID, old_string="&quot;hi&quot;", new_string="&quot;bye&quot; &amp;"
    )

    expected = 'say &quot;bye&quot; &amp; — keep: a &lt; b'
    assert res["ok"] is True and res["replacements"] == 1, res
    assert coll.inserted[0]["content"] == expected      # המצב, לא ערך ההחזרה
    assert res["stored_as_sent"] is True
    # תשובת הכתיבה בלי הגוף: ה-hash מאמת אותה, והגוף נקרא בחזרה למטה.
    assert "content" not in res["note"]
    assert res["note"]["content_sha256"] == hashlib.sha256(expected.encode("utf-8")).hexdigest()

    after = handlers.get_note(b, 7, note_id=_NOTE_OID, is_admin=False)
    assert after["note"]["content"] == expected
    assert after["version"] == 2
    # הגוף שדווח כגרסה 1 הוא בית-בית מה ש-get_note_version(1) מחזיר עכשיו.
    assert b.get_note_version(7, note_id=_NOTE_OID, version=1)["content"] == stored


# ==========================================================================
# תשובת הכתיבה של פתק — ממה שנשמר, לא ממה שביקשו לשמור
#
# אותו חוזה של ``save_file`` בקבצים: ``note.content_sha256`` מהגוף ששמור, ו-
# ``stored_as_sent`` שמשווה אותו למה שהכלי התכוון לשמור. בעדכון — מהמסמך ש-
# ``find_one_and_update`` החזיר; ביצירה — מקריאה חוזרת לפי ה-``_id``. עד אוקטובר
# 2026 התשובה הייתה הד של הבקשה (``_as_note({**note, **updates})``), ולכן שכבה
# ששינתה את הגוף בדרך — כמו ``html.unescape`` — לא נראתה בה.
#
# שורת ה-``WARNING`` נבדקת כאן ב-``caplog``, כלומר שהרשומה נוצרת, עם המספרים ובלי
# התוכן. שהיא גם מגיעה לפלט של השירות נבדק בתהליך נקי ב-
# ``tests/test_mcp_stored_as_sent_log.py`` — אותה פונקציה, ``_content_verdict``.


def _sha(text):
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _unescape(text):
    """השכבה שהייתה בדרך עד אוקטובר 2026."""
    import html

    return html.unescape(text)


class _LayerColl(_NoteColl):
    """``sticky_notes`` שבו שכבה בדרך משנה את הגוף לפני שהוא נכתב — מה שהרשת נועדה לתפוס."""

    def __init__(self, rewrite):
        super().__init__()
        self.rewrite = rewrite

    def insert_one(self, doc):
        written = {**doc, "content": self.rewrite(doc["content"])}
        res = super().insert_one(written)
        doc["_id"] = written["_id"]  # כמו pymongo, שמוסיף את ה-``_id`` למסמך של הקורא
        return res

    def find_one_and_update(self, filt, update, **kw):
        sets = dict(update.get("$set", {}))
        if "content" in sets:
            sets["content"] = self.rewrite(sets["content"])
        return super().find_one_and_update(filt, {**update, "$set": sets}, **kw)


class _ReadBackColl(_NoteColl):
    """הכתיבה מצליחה; הקריאה החוזרת לפי ``_id`` זורקת את ``error``, או לא מוצאת כלום."""

    def __init__(self, error=None):
        super().__init__()
        self.error = error

    def find_one(self, query, projection=None):
        if any(d.get("_id") == query.get("_id") for d in self.inserted):
            if self.error is not None:
                raise self.error
            return None
        return super().find_one(query, projection)


class _OrderColl(_NoteColl):
    """מקליט את סדר הקריאות — כדי לראות שהאוסף לקריאה החוזרת נקשר לפני ה-insert."""

    def __init__(self):
        super().__init__()
        self.events = []

    def with_options(self, **kw):
        self.events.append("with_options")
        return super().with_options(**kw)

    def insert_one(self, doc):
        self.events.append("insert_one")
        return super().insert_one(doc)


class _LateWriterColl(_NoteColl):
    """כתיבה של הוובאפ שנוחתת **מיד אחרי** הכתיבה שלנו, לפני שמישהו קורא שוב."""

    def __init__(self, late_body):
        super().__init__()
        self.late_body = late_body

    def find_one_and_update(self, filt, update, **kw):
        after = super().find_one_and_update(filt, update, **kw)
        for doc in self.inserted:
            doc["content"] = self.late_body
        return after


def _board_backend(coll, monkeypatch):
    b = _backend_with(coll, monkeypatch, {"now": 500.0})
    monkeypatch.setattr(b, "_notes_coll", lambda: coll)
    monkeypatch.setattr(b, "_canonical_board_id", lambda board: "b1", raising=False)
    monkeypatch.setattr(b, "_owned_board", lambda uid, bid: {"_id": "b1"}, raising=False)
    return b


def _create_board_note(b, content):
    return b.create_board_note(7, board_id="b1", content=content, color="yellow", mode="surface")


def test_a_create_answers_from_the_read_back_with_the_hash_of_the_stored_body(monkeypatch):
    """ההצלחה התקינה: ``stored_as_sent: true``, וה-hash של מה שבאוסף.

    והקריאה החוזרת מבקשת את ה-primary — אחרת משני שעוד לא ראה את הכתיבה היה עונה "לא נמצא".
    """
    from pymongo import ReadPreference

    sent = "&amp; &lt;div&gt; &quot;\n`&amp;`\n"
    coll = _NoteColl()
    b = _board_backend(coll, monkeypatch)

    res = _create_board_note(b, sent)

    assert res["ok"] is True and res["stored_as_sent"] is True, res
    assert "content_diff" not in res
    assert coll.inserted[0]["content"] == sent
    # בלי הגוף, ועם ה-hash של מה שבאוסף ועם המקום שבו הפתק יושב (``_note_write_answer``).
    assert "content" not in res["note"]
    assert res["note"]["content_sha256"] == _sha(sent)
    assert res["note"]["board_id"] == "b1"
    assert res["note"]["id"] == str(coll.inserted[0]["_id"])
    assert coll.read_preferences == [ReadPreference.PRIMARY]


def test_a_layer_that_changes_the_body_on_create_is_reported_not_echoed(monkeypatch, caplog):
    """שכבה שמפענחת בדרך: התשובה מתארת את מה שנשמר, ומסמנת שהוא שונה.

    ``a &amp; b`` מול ``a & b``: הקידומת המשותפת ``a &`` (3 בתים), החלון ``amp;`` (4
    בתים) מול כלום, והסיומת המשותפת `` b``.
    """
    import logging

    coll = _LayerColl(_unescape)
    b = _board_backend(coll, monkeypatch)

    with caplog.at_level(logging.WARNING, logger="mcp_server.backend"):
        res = _create_board_note(b, "a &amp; b")

    stored = coll.inserted[0]["content"]
    assert stored == "a & b"
    assert res["ok"] is True and res["stored_as_sent"] is False, res
    # גם כשמה שנשמר שונה הגוף אינו חוזר: ``content_diff`` אומר איפה, וה-hash הוא של מה שנשמר.
    assert "content" not in res["note"]
    assert res["note"]["content_sha256"] == _sha(stored)
    diff = res["content_diff"]
    assert (diff["line"], diff["offset_bytes"], diff["intended_bytes"], diff["stored_bytes"]) == (1, 3, 4, 0)
    assert (diff["intended_total_bytes"], diff["stored_total_bytes"]) == (9, 5)

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1, warnings
    assert "mcp write create_board_note: stored content differs" in warnings[0]
    assert "offset_bytes=3" in warnings[0] and "intended_bytes=4" in warnings[0]
    assert "&amp;" not in warnings[0] and "a & b" not in warnings[0]


@pytest.mark.parametrize("found", ["db_error", "nothing"])
def test_a_create_whose_read_back_fails_is_still_ok_with_stored_as_sent_null(monkeypatch, caplog, found):
    """הכתיבה קרתה, ולכן ``ok: true`` — ``ok: false`` היה גורם לסוכן ליצור פתק שני.

    ``note`` נושא רק ``id``, בלי hash: hash מהקלט הוא ה-hash שתמיד "תקין".
    """
    import logging

    from pymongo.errors import AutoReconnect

    coll = _ReadBackColl(AutoReconnect("primary went away") if found == "db_error" else None)
    b = _board_backend(coll, monkeypatch)

    with caplog.at_level(logging.WARNING, logger="mcp_server.backend"):
        res = _create_board_note(b, "שלום")

    assert len(coll.inserted) == 1
    assert res == {"ok": True, "note": {"id": str(coll.inserted[0]["_id"])}, "stored_as_sent": None}
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1, [r.getMessage() for r in warnings]
    expected = "could not read back" if found == "db_error" else "was not found on read-back"
    assert expected in warnings[0].getMessage()
    assert "שלום" not in warnings[0].getMessage()


def test_a_bug_in_the_read_back_is_raised_not_reported_as_null(monkeypatch):
    """רק שגיאת מסד היא "לא הצלחתי לקרוא". ``TypeError`` הוא באג — ``null`` היה מסתיר אותו."""
    coll = _ReadBackColl(TypeError("a bug, not the database"))
    b = _board_backend(coll, monkeypatch)

    with pytest.raises(TypeError):
        _create_board_note(b, "שלום")


def test_the_read_back_collection_is_bound_before_the_insert(monkeypatch):
    """אוסף בלי ``with_options`` נופל לפני שנכתב דבר — לא אחרי שהפתק כבר נוצר."""
    coll = _OrderColl()
    b = _board_backend(coll, monkeypatch)

    assert _create_board_note(b, "שלום")["ok"] is True

    assert coll.events == ["with_options", "insert_one"]


def test_an_update_answers_from_the_document_the_write_returned(monkeypatch):
    """``find_one_and_update`` עם ``ReturnDocument.AFTER`` — המצב שהכתיבה **הזו** השאירה.

    הוובאפ כותב לאותו פתק מיד אחרי. קריאה נפרדת אחרי הכתיבה הייתה רואה את הגוף שלו,
    ומדווחת ``stored_as_sent: false`` על שינוי שהכלי לא עשה.
    """
    coll = _LateWriterColl(late_body="the web app's body")
    coll.inserted.append(_stored_note("old", board_id=_VALID_BOARD))
    b = _note_backend(_NoteDb(coll))

    res = b.update_note(7, note_id=_NOTE_OID, fields={"content": "new &amp; body"})

    assert coll.inserted[0]["content"] == "the web app's body"  # הכתיבה המאוחרת נחתה
    assert res["ok"] is True and res["stored_as_sent"] is True, res
    # ה-hash הוא של הגוף שהכתיבה **הזו** השאירה, ולא של הגוף של הוובאפ. הגוף עצמו אינו בתשובה.
    assert "content" not in res["note"]
    assert res["note"]["content_sha256"] == _sha("new &amp; body")


def test_a_layer_that_changes_the_body_on_update_is_reported(monkeypatch):
    coll = _LayerColl(_unescape)
    coll.inserted.append(_stored_note("old", board_id=_VALID_BOARD))
    b = _note_backend(_NoteDb(coll))

    res = b.update_note(7, note_id=_NOTE_OID, fields={"content": "x &lt;y&gt;"})

    assert coll.inserted[0]["content"] == "x <y>"
    assert res["ok"] is True and res["stored_as_sent"] is False, res
    assert "content" not in res["note"]
    assert res["note"]["content_sha256"] == _sha("x <y>")
    assert res["content_diff"]["offset_bytes"] == 2


def test_an_update_that_writes_no_body_has_a_hash_and_no_verdict(monkeypatch):
    """צבע בלבד: אין גוף שהכלי התכוון לשמור, ולכן אין ``stored_as_sent`` — רק ה-hash."""
    coll = _NoteColl()
    coll.inserted.append(_stored_note("body &amp;", board_id=_VALID_BOARD))
    b = _note_backend(_NoteDb(coll))

    res = b.update_note(7, note_id=_NOTE_OID, fields={"color": "pink_light"})

    assert res["ok"] is True, res
    assert "stored_as_sent" not in res and "content_diff" not in res
    assert res["note"]["content_sha256"] == _sha("body &amp;")
    assert coll.inserted[0]["color"] == "pink_light"


def test_an_update_whose_written_body_comes_back_as_no_string_raises(monkeypatch):
    """הכתיבה שלנו שמה שם מחרוזת. מסמך שחזר ממנה בלי מחרוזת הוא חוזה שנשבר, לא ``stored_as_sent: false``."""
    coll = _LayerColl(lambda text: None)
    coll.inserted.append(_stored_note("old", board_id=_VALID_BOARD))
    b = _note_backend(_NoteDb(coll))

    with pytest.raises(TypeError):
        b.update_note(7, note_id=_NOTE_OID, fields={"content": "new"})


def test_the_expected_content_gate_compares_the_stored_body_only(monkeypatch):
    """``expected_content`` מושווה לגוף כמו שהוא שמור. עד אוקטובר 2026 גם הגרסה המפוענחת
    שלו עברה את השער, כי ``_as_note`` פענח את מה שהקורא קיבל."""
    coll = _NoteColl()
    coll.inserted.append(_stored_note("say &quot;hi&quot;", board_id=_VALID_BOARD))
    b = _note_backend(_NoteDb(coll))

    decoded = b.update_note(7, note_id=_NOTE_OID, fields={"content": "x"}, expected_content='say "hi"')
    assert decoded == {"ok": False, "error": "conflict"}
    assert coll.inserted[0]["content"] == "say &quot;hi&quot;"

    stored = b.update_note(7, note_id=_NOTE_OID, fields={"content": "x"}, expected_content="say &quot;hi&quot;")
    assert stored["ok"] is True and stored["stored_as_sent"] is True, stored
    assert coll.inserted[0]["content"] == "x"


# ---------- ארכיון ----------
#
# הארכיון הוא היעד הרביעי (``archived_at``, תאריך). מה שה-MCP חייב לדעת עליו: לומר על פתק
# שהוא בארכיון — ב-``get_note``, בפגיעת חיפוש ובשורת הפריימר — ולא לספור פתקי ארכיון בתקרת
# המשתמש כשהוא יוצר פתק. הספירה כאן מול דמה; מול מונגו אמיתי — ``test_note_archive_mongo.py``.

import datetime as _dt  # noqa: E402

_ARCHIVED_AT = _dt.datetime(2026, 10, 25, 9, 0, tzinfo=_dt.timezone.utc)


def test_get_note_says_an_archived_note_is_in_the_archive():
    """בלי ``archived_at`` בהכרעה, פתק ארכיון היה ``unknown`` — והסוכן לא היה יודע איפה הוא."""
    coll = _NoteColl()
    coll.inserted.append(_stored_note("x", title="שם", archived_at=_ARCHIVED_AT))
    b = _note_backend(_NoteDb(coll))

    res = b.get_note(7, note_id=_NOTE_OID)

    assert res["target"] == "archive"
    assert not ({"board_id", "file_name", "file_id", "repo_name", "repo_path"} & set(res))
    assert res["note"]["archived_at"] == _ARCHIVED_AT.isoformat()


def test_a_search_hit_on_an_archived_note_says_archive():
    """פגיעת חיפוש נבנית מהיטלה צרה (``_NOTE_REF_FIELDS``); בלי ``archived_at`` שם — ``unknown``."""
    from mcp_server.backend import _NOTE_REF_FIELDS, _as_note_ref

    doc = {"_id": "OID", "title": "שם", "archived_at": _ARCHIVED_AT, "updated_at": _ARCHIVED_AT}
    projected = {k: v for k, v in doc.items() if k == "_id" or k in _NOTE_REF_FIELDS}

    assert _as_note_ref(projected)["target"] == "archive"


def test_the_primer_says_a_pending_note_is_in_the_archive():
    from mcp_server.primer import _pending_item

    line = _pending_item({"target": "archive", "title": "שם", "note_id": "n1"})

    assert line == '"שם" בארכיון (note_id n1)'


class _ArchiveCountColl(_IndexSpyColl):
    """``count_documents`` עם הסמנטיקה של מונגו לשני המסננים של הארכיון.

    ``None`` = השדה חסר או ``null`` (MongoDB Manual, "Query for Null or Missing Fields"), ו-
    ``{"$type": "date"}`` = תאריך. כל מפתח אחר — שוויון. כך הדמה עונה על השאלה "מה נספר",
    ולא רק "מה נשאל".
    """

    def count_documents(self, query, *a, **k):
        def match(doc):
            for key, want in query.items():
                have = doc.get(key)
                if want is None:
                    if have is not None:
                        return False
                elif isinstance(want, dict) and want == {"$type": "date"}:
                    if not isinstance(have, _dt.datetime):
                        return False
                elif have != want:
                    return False
            return True

        return sum(1 for doc in self.inserted if match(doc))


def _full_of(kind):
    from sticky_notes_target import MAX_NOTES_PER_USER

    coll = _ArchiveCountColl()
    for i in range(MAX_NOTES_PER_USER):
        doc = {"_id": f"old{i}", "user_id": 7, "content": "x"}
        doc.update({"archived_at": _ARCHIVED_AT} if kind == "archive" else {"board_id": "other"})
        coll.inserted.append(doc)
    return coll


def _board_backend_on(coll, monkeypatch):
    b = _backend_with(coll, monkeypatch, {"now": 0.0})
    _verified(b, _EnforcedIndex.BOARD_TITLE)
    monkeypatch.setattr(b, "_notes_coll", lambda: coll)
    monkeypatch.setattr(b, "_canonical_board_id", lambda board: "b1", raising=False)
    monkeypatch.setattr(b, "_owned_board", lambda uid, bid: {"_id": "b1"}, raising=False)
    monkeypatch.setitem(__import__("sys").modules, "user_roles",
                        type("M", (), {"is_admin": staticmethod(lambda uid: False)}))
    return b


def test_archived_notes_do_not_fill_the_per_user_cap_of_a_board_note(monkeypatch):
    """1000 פתקים בארכיון, אפס פעילים — פתק לוח חדש נוצר. והבקרה: 1000 פעילים — נדחה.

    בלי הבקרה, "נוצר" היה נכון גם לקוד שאינו סופר כלום.
    """
    archived = _full_of("archive")
    res = _board_backend_on(archived, monkeypatch).create_board_note(
        7, board_id="b1", content="חדש", color="#FFFFCC", mode="surface")
    assert res.get("ok") is True, res

    active = _full_of("board")
    res = _board_backend_on(active, monkeypatch).create_board_note(
        7, board_id="b1", content="חדש", color="#FFFFCC", mode="surface")
    assert res["error"] == "too_many_notes"


def test_archived_notes_do_not_fill_the_per_user_cap_of_a_repo_note(monkeypatch):
    archived = _full_of("archive")
    b = _repo_backend(_RepoDB(archived), monkeypatch)
    res = b.create_repo_note(7, repo_name="CodeBot", repo_path="a.py",
                             content="חדש", color="#FFFFCC", mode="surface")
    assert res.get("ok") is True, res

    active = _full_of("board")
    b = _repo_backend(_RepoDB(active), monkeypatch)
    res = b.create_repo_note(7, repo_name="CodeBot", repo_path="a.py",
                             content="חדש", color="#FFFFCC", mode="surface")
    assert res["error"] == "too_many_notes"


def test_the_notes_collection_builds_the_archive_list_index():
    """הרשימה של עמוד הארכיון ממוינת ב-``archived_at`` יורד ושובר שוויון ``_id`` — האינדקס
    הזה עונה עליה בלי מיון בזיכרון (נמדד ב-explain: ``test_note_archive_mongo.py``)."""
    built = _mcp_built_indexes()

    assert built["user_archived_idx"] == (("user_id", 1), ("archived_at", -1), ("_id", -1))


@pytest.mark.parametrize(("given", "forwarded"), [
    (True, True), (False, False), ("true", False), ("false", False), (1, False), (None, False),
])
def test_only_true_brings_the_archive_into_the_search(given, forwarded):
    """ה-handler נקרא גם ישירות, בלי pydantic של הכלי באמצע, ולכן רק ``True`` עובר הלאה:
    ``"false"`` הוא אמת לפי ``bool()``, והיה חושף את הארכיון דווקא כשביקשו שלא."""
    b = _RepoNotesBackend()
    handlers.search_notes(b, 7, is_admin=False, query="x", include_archived=given)

    assert b.last_kwargs["include_archived"] is forwarded


def test_without_the_archive_flag_the_search_sends_what_it_sent_before():
    """תוספתיות: קריאה בלי הפרמטר — ``include_archived`` כבוי, וכל השאר כמו קודם."""
    b = _RepoNotesBackend()
    handlers.search_notes(b, 7, is_admin=False, query="x")

    assert b.last_kwargs == {"query": "x", "limit": b.last_kwargs["limit"], "is_admin": False,
                             "search_content": False, "content_query": None, "include_archived": False}


def test_the_notes_collection_builds_the_index_of_the_search_without_the_archive():
    """החיפוש בלי הארכיון (``archived_at: None``) ממוין ב-``updated_at`` יורד. בלי האינדקס הזה
    תוכנית של מילה נדירה נשמרת במטמון ומשרתת גם מילה נפוצה, וקוראת את כל הפתקים הפעילים (נמדד
    בפרופיילר: ``test_note_archive_mongo.py``). ה-MCP בונה אותו כי זה החיפוש שרץ בו."""
    built = _mcp_built_indexes()

    assert built["user_archived_updated_idx"] == (("user_id", 1), ("archived_at", 1), ("updated_at", -1))


def test_the_notes_collection_builds_the_files_page_pinned_index():
    """כל אינדקס פתקים נוגע בשלושה מקומות, וה-MCP הוא אחד מהם: אותו מפרט בדיוק כמו בוובאפ, כך שסדר
    העלייה של שני השירותים אינו משנה את מה שנבנה. נופל אם השורה תוסר מ-``_notes_coll``."""
    built = _mcp_built_indexes()

    assert built["files_page_pinned_idx"] == (("user_id", 1), ("files_page_pinned_at", 1), ("_id", 1))
