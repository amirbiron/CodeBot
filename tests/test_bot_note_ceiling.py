"""ההערה של קובץ בבוט: עד ``FILE_DESCRIPTION_MAX_CHARS`` תווים, ואף מסלול אינו חותך אותה בשקט.

"הערה" בבוט היא ה-``description`` של הקובץ. שלושה מקומות מקבלים אותה — קובץ חדש (``GET_NOTE``),
עריכת הערה (``EDIT_CODE``) ו-``/save`` — ועד ינואר 2027 כולם חתכו ל-280 תווים וענו "✅". ב-``/save`` היא
גם לא נשמרה בכלל: התנאי על ``saving_file`` תפס את ההודעה עם ההערה לפני הענף שקולט אותה.

**דרך ה-handlers הרשומים** (``tests/_bot_chat.py``), ומה שנשמר נקרא מהאוסף, מעל ``Repository`` אמיתי. בכל
ערוץ שני אורכים: בתקרה בדיוק — נשמר במלואו; תו אחד מעליה — הודעה עם המספרים, שום דבר לא נשמר, והשיחה
נשארת באותו שלב כך שההודעה הבאה היא שוב הערה. הטקסט בעברית, כדי שספירה של בתים תיפול.

ובסוף — ההודעות שמציגות הערה ארוכה: ``/versions``, ו"הצג עוד" / "הצג פחות". טלגרם דוחה הודעה שארוכה מ-
``TELEGRAM_MAX_LENGTH``, ולכן הערה בתקרה שם היא הודעה שלא נשלחת. ומה שההערה תופסת אינו נשאר לקוד, ולכן
ב"הצג עוד" נבדק גם שהקוד רציף: אף שורה לא נופלת בין שני חלונות.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone

import pytest

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _bot_chat import USER, Chat, conversation, entry_callback, save_command_callbacks, text_callback
from _save_layer_harness import clear_local_cache, install_fake_collections, latest, load_production_config

from file_description import FILE_DESCRIPTION_MAX_CHARS
from handlers.advisor_text import TELEGRAM_MAX_LENGTH, utf16_length
from handlers.states import EDIT_CODE, GET_CODE, GET_FILENAME, GET_NOTE

NAME = "note.py"
AT_CEILING = "א" * FILE_DESCRIPTION_MAX_CHARS
OVER = "א" * (FILE_DESCRIPTION_MAX_CHARS + 1)
NUMBERS = f"{FILE_DESCRIPTION_MAX_CHARS + 1:,} תווים, והמקסימום הוא {FILE_DESCRIPTION_MAX_CHARS:,}"
STAMP = datetime(2026, 3, 7, 9, 15, tzinfo=timezone.utc)


@pytest.fixture
def store(monkeypatch):
    monkeypatch.delenv("USE_NEW_SAVE_FLOW", raising=False)
    load_production_config(monkeypatch)
    yield install_fake_collections(monkeypatch)
    clear_local_cache()


def _doc(**overrides):
    return {"_id": 101, "user_id": USER, "file_name": NAME, "code": "x = 1\n", "programming_language": "python",
            "description": "ישנה", "tags": [], "version": 1, "is_active": True, "created_at": STAMP,
            "updated_at": STAMP, **overrides}


# ---------------------------------------------------------------------------
# קובץ חדש
# ---------------------------------------------------------------------------


def _chat_waiting_for_a_note():
    states, _ = conversation()
    chat = Chat()
    assert chat.text(text_callback(states[GET_CODE]), "x = 1") == GET_FILENAME
    assert chat.text(text_callback(states[GET_FILENAME]), NAME) == GET_NOTE
    return chat, text_callback(states[GET_NOTE])


def test_a_new_file_keeps_a_note_at_the_ceiling(store):
    chat, note = _chat_waiting_for_a_note()
    chat.text(note, AT_CEILING)
    assert latest(store.code_snippets, USER, NAME)["description"] == AT_CEILING


def test_a_new_file_refuses_a_longer_note_and_waits_for_another(store):
    chat, note = _chat_waiting_for_a_note()

    assert chat.text(note, OVER) == GET_NOTE
    assert NUMBERS in chat.replies[-1]
    assert not store.code_snippets.docs, "הקובץ נשמר בלי ההערה שהמשתמש כתב"

    chat.text(note, "הערה קצרה")
    saved = latest(store.code_snippets, USER, NAME)
    assert (saved["description"], saved["code"]) == ("הערה קצרה", "x = 1")


# ---------------------------------------------------------------------------
# עריכת הערה. יש שתי ``receive_new_code``: זו שרשומה בשיחה, וזו שב-``handlers/file_view.py``
# ---------------------------------------------------------------------------


def _registered(states):
    return text_callback(states[EDIT_CODE])


def _from_file_view(_states):
    from handlers.file_view import receive_new_code

    return receive_new_code


@pytest.fixture(params=[_registered, _from_file_view], ids=["conversation_handlers", "file_view"])
def editing(request, store):
    """שיחה שממתינה להערה חדשה, אחרי לחיצה על "ערוך הערה"."""
    def start(**doc):
        store.code_snippets.insert_one(_doc(**doc))
        states, entry_points = conversation()
        chat = Chat()
        chat.user_data["files_cache"] = {"0": _doc(**doc)}
        assert chat.tap(entry_callback(entry_points, "edit_note_0"), "edit_note_0") == EDIT_CODE
        return chat, request.param(states)
    return start


def test_editing_keeps_a_note_at_the_ceiling(store, editing):
    chat, receive = editing()
    chat.text(receive, AT_CEILING)
    saved = latest(store.code_snippets, USER, NAME)
    assert (saved["version"], saved["description"]) == (2, AT_CEILING)
    assert "✅" in chat.replies[-1]


def test_editing_refuses_a_longer_note_and_waits_for_another(store, editing):
    chat, receive = editing()

    assert chat.text(receive, OVER) == EDIT_CODE
    assert NUMBERS in chat.replies[-1] and "✅" not in chat.replies[-1]
    assert latest(store.code_snippets, USER, NAME)["version"] == 1, "נשמרה גרסה למרות הסירוב"

    # אותה שיחה: ההודעה הבאה היא הערה, ולא קוד חדש לקובץ.
    chat.text(receive, "הערה קצרה")
    saved = latest(store.code_snippets, USER, NAME)
    assert (saved["version"], saved["description"], saved["code"]) == (2, "הערה קצרה", "x = 1\n")


def test_sending_back_a_long_stored_note_is_not_refused(store, editing):
    """הערה ישנה שארוכה מהתקרה, שנשלחת כמו שהיא, אינה טקסט חדש."""
    chat, receive = editing(description=OVER)
    chat.text(receive, OVER)
    saved = latest(store.code_snippets, USER, NAME)
    assert (saved["version"], saved["description"]) == (2, OVER)


def test_the_word_for_deleting_still_clears_the_note(store, editing):
    chat, receive = editing()
    chat.text(receive, "מחק")
    saved = latest(store.code_snippets, USER, NAME)
    assert (saved["version"], saved["description"]) == (2, "")


# ---------------------------------------------------------------------------
# ``/save``
# ---------------------------------------------------------------------------


@pytest.fixture
def save_command(store, monkeypatch):
    """שיחה שבה הקוד כבר נשלח אחרי ``/save``, והבוט שאל על ההערה."""
    import database
    import main

    # ראו ``test_the_save_command_cleans_before_the_save`` ב-``tests/test_bot_paste_cleanup_flows.py``.
    monkeypatch.setattr(main, "db", store.dbm)
    monkeypatch.setattr(main, "CodeSnippet", database.CodeSnippet)
    save, text = save_command_callbacks(main.CodeKeeperBot())
    chat = Chat()
    chat.text(save, f"/save {NAME} #tag", args=[NAME, "#tag"])
    chat.text(text, "def f():\n    return 1")
    assert "הערה" in chat.replies[-1] and not store.code_snippets.docs
    return chat, text


def test_the_save_command_keeps_the_note(store, save_command):
    chat, text = save_command
    chat.text(text, AT_CEILING)
    saved = latest(store.code_snippets, USER, NAME)
    assert (saved["description"], saved["code"], saved["tags"]) == (AT_CEILING, "def f():\n    return 1", ["tag"])
    assert "✅" in chat.replies[-1]


def test_the_save_command_refuses_a_longer_note_and_waits_for_another(store, save_command):
    chat, text = save_command
    chat.text(text, OVER)
    assert NUMBERS in chat.replies[-1] and not store.code_snippets.docs

    chat.text(text, "הערה קצרה")
    saved = latest(store.code_snippets, USER, NAME)
    assert (saved["description"], saved["code"]) == ("הערה קצרה", "def f():\n    return 1")


@pytest.mark.parametrize("word", ["דלג", "skip", "ללא"])
def test_the_save_command_still_skips_the_note(store, save_command, word):
    chat, text = save_command
    chat.text(text, word)
    saved = latest(store.code_snippets, USER, NAME)
    assert (saved["description"], saved["code"]) == ("", "def f():\n    return 1")


def test_a_note_with_angle_brackets_does_not_break_the_answer(store, save_command):
    """התשובה נשלחת כ-HTML. הערה עם ``<`` בלי escape היא הודעה שטלגרם דוחה, אחרי שהקובץ כבר נשמר."""
    chat, text = save_command
    chat.text(text, "מחזיר <b> כש-a < b")
    assert latest(store.code_snippets, USER, NAME)["description"] == "מחזיר <b> כש-a < b"
    assert "מחזיר &lt;b&gt; כש-a &lt; b" in chat.replies[-1]


# ---------------------------------------------------------------------------
# הודעות שמציגות הערה ארוכה
# ---------------------------------------------------------------------------


def _versions_message(store, docs) -> str:
    from bot_handlers import AdvancedBotHandlers

    # מהחדשה לישנה, כמו ש-``get_all_versions`` מבקש: הדמה של ``find`` מתעלמת מ-``sort``.
    for doc in sorted(docs, key=lambda d: -d["version"]):
        store.code_snippets.insert_one(doc)
    chat = Chat()
    handlers = object.__new__(AdvancedBotHandlers)
    chat.text(handlers.versions_command, f"/versions {NAME}", args=[NAME])
    assert len(chat.replies) == 1, chat.replies
    return chat.replies[0]


def test_versions_with_notes_at_the_ceiling_fit_in_one_message(store):
    message = _versions_message(store, [_doc(_id=i, version=i, description=AT_CEILING) for i in range(1, 7)])
    assert len(message) <= TELEGRAM_MAX_LENGTH
    assert [int(n) for n in re.findall(r"\*\*גרסה (\d+)\*\*", message)] == [6, 5, 4, 3, 2, 1]
    assert message.count("א" * 99 + "…") == 6 and "א" * 100 not in message


def test_versions_of_a_file_with_many_versions_say_how_many_are_left_out(store):
    message = _versions_message(store, [_doc(_id=i, version=i, description=AT_CEILING) for i in range(1, 81)])
    assert len(message) <= TELEGRAM_MAX_LENGTH
    shown = [int(n) for n in re.findall(r"\*\*גרסה (\d+)\*\*", message)]
    assert shown == list(range(80, 80 - len(shown), -1)) and len(shown) > 10
    assert message.endswith(f"ועוד {80 - len(shown)} גרסאות ישנות יותר")


def test_the_oldest_version_is_shown_when_it_exactly_fits(store):
    """מקום לשורת ההשמטה נשמר רק כשיש מה להשמיט: רשימה שנכנסת כולה מוצגת כולה."""
    def message(note_length, oldest_length):
        store.code_snippets.docs.clear()
        return _versions_message(store, [
            _doc(_id=i, version=i, description="א" * (note_length if i > 1 else oldest_length)) for i in range(1, 31)])

    def spare(note_length):
        return TELEGRAM_MAX_LENGTH - utf16_length(message(note_length, 1))

    # האורך של שאר ההערות שמשאיר לגרסה הישנה מקום של פחות מהערה מלאה, ואז היא ממלאת אותו בדיוק.
    others = next(n for n in range(1, 100) if 0 <= spare(n) < 99 and "ועוד" not in message(n, 1))
    oldest = 1 + spare(others)

    full = message(others, oldest)
    assert utf16_length(full) == TELEGRAM_MAX_LENGTH
    assert "**גרסה 1**" in full and "ועוד" not in full

    over = message(others, oldest + 1)
    assert utf16_length(over) <= TELEGRAM_MAX_LENGTH
    assert "**גרסה 2**" in over and "**גרסה 1**" not in over
    assert over.endswith("ועוד גרסה אחת ישנה יותר")


def test_the_line_about_older_versions_never_pushes_the_message_over(store):
    """אורכי הערה שונים, כדי שהמקום שנשאר אחרי הגרסה האחרונה שנכנסה יהיה בכל גודל, גם קצר מהשורה עצמה."""
    for length in range(60, 100):
        store.code_snippets.docs.clear()
        message = _versions_message(store, [_doc(_id=i, version=i, description="א" * length) for i in range(1, 51)])
        assert "ועוד" in message and utf16_length(message) <= TELEGRAM_MAX_LENGTH, length


def test_versions_with_emoji_are_measured_like_every_other_message(store):
    """ב-UTF-16, כמו ``split_message``: שם אימוג'י הוא שניים."""
    message = _versions_message(store, [_doc(_id=i, version=i, description="💫" * 200) for i in range(1, 41)])
    assert "ועוד" in message and utf16_length(message) <= TELEGRAM_MAX_LENGTH


def test_versions_escape_the_note_so_that_the_cut_leaves_no_open_markdown(store):
    """סימן ``*`` פתוח הוא הודעה שטלגרם דוחה, והקיצור יכול להשאיר כזה גם מהערה תקינה."""
    message = _versions_message(store, [_doc(description="*" + "א" * 200 + "* _x_")])
    assert "\\*" + "א" * 98 + "…" in message


def test_versions_show_brackets_and_backslashes_as_they_are(store):
    assert "📝 fix (parser) a\\b\n" in _versions_message(store, [_doc(description="fix (parser) a\\b")])


# ---------------------------------------------------------------------------
# "הצג עוד" / "הצג פחות"
# ---------------------------------------------------------------------------

CODE = "".join(f"line_{i:04d} = {i * 7919}\n" for i in range(900))


def _span(message):
    """היכן בקוד מתחיל ונגמר מה שההודעה מציגה. כל שורה ב-``CODE`` שונה, ולכן המקום יחיד."""
    block = re.search(r"<pre><code>(.*)</code></pre>", message, re.S)
    shown = html.unescape(block.group(1)) if block else re.search(r"```python\n(.*)```", message, re.S).group(1)
    shown = shown.removeprefix("…\n")
    if CODE.count(shown) == 0:
        shown = shown.removesuffix("\n")  # MarkdownV2 מוסיף שורה לפני סגירת הבלוק
    assert CODE.count(shown) == 1, shown[:80]
    start = CODE.index(shown)
    return start, start + len(shown)


@pytest.mark.parametrize("mode", ["idx", "direct"])
@pytest.mark.parametrize("note", [
    "", AT_CEILING, "💫" * FILE_DESCRIPTION_MAX_CHARS, '"' * FILE_DESCRIPTION_MAX_CHARS, "א" * 5000,
], ids=["no_note", "ceiling", "emoji", "escaped", "legacy"])
def test_more_and_less_walk_through_the_whole_file_without_gaps(store, monkeypatch, mode, note):
    """מהתצוגה הראשונה ועד סוף הקובץ ובחזרה: כל חלון נוגע בקודם, והמספר שעל הכפתור הוא מה שנוסף.

    הערה ישנה שארוכה מהתקרה (``legacy``) מוצגת חתוכה: במלואה היא לבדה ארוכה מהודעה. ``escaped`` — תו שב-HTML
    הוא שישה, ובהודעה אחד.
    """
    import conversation_handlers as ch
    from src.infrastructure import composition

    doc = _doc(code=CODE, description=note)
    store.code_snippets.insert_one(dict(doc))
    monkeypatch.setattr(composition, "get_files_facade", lambda: store.dbm, raising=False)
    chat = Chat()
    chat.user_data["files_cache"] = {"0": doc}

    def tap(data, length=utf16_length):
        chat.tap(ch.handle_callback_query, data)
        message = chat.replies[-1]
        plain = html.unescape(message)
        assert note in plain if len(note) <= FILE_DESCRIPTION_MAX_CHARS else AT_CEILING[1:] + "…\n" in plain
        visible = html.unescape(re.sub(r"</?(?:b|i|pre|code)>", "", message))
        assert length(visible) <= TELEGRAM_MAX_LENGTH
        return _span(message)

    # התצוגה הראשונה נבנית ב-``handlers/file_view.py``, ושם המדידה בתווים.
    start, end = tap("view_0" if mode == "idx" else f"view_direct_{NAME}", length=len)
    assert start == 0
    steps = 0
    while (more := chat.button("הצג עוד")) is not None:
        new_start, new_end = tap(more.callback_data)
        assert new_start <= end < new_end, "נפל קוד בין שני חלונות"
        assert int(re.search(r"\d+", more.text).group()) == CODE[end:new_end].count("\n")
        start, end, steps = new_start, new_end, steps + 1
    assert end == len(CODE) and steps > 3

    while (less := chat.button("הצג פחות")) is not None:
        new_start, new_end = tap(less.callback_data)
        assert start <= new_end < end, "נפל קוד בין שני חלונות"
        assert int(re.search(r"\d+", less.text).group()) == CODE[new_end:end].count("\n")
        start, end = new_start, new_end
    assert start == 0, "'הצג פחות' נגמר לפני תחילת הקובץ"
