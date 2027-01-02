"""קוד שמודבק בבוט עובר ניקוי מינימלי אחד, ממש לפני השמירה — ורק הוא.

**דרך ה-handlers הרשומים.** השיחה נבנית ב-
``conversation_handlers.get_save_conversation_handler()``, והטסט שולף ממנה את
ה-callback של כל מצב (``GET_CODE`` ← ``GET_FILENAME`` ← ``GET_NOTE``, ו-``EDIT_CODE``)
ואת נקודת הכניסה לעריכה, ומריץ אותם בסדר שהמשתמש עובר. ``/save`` נשלף מה-
handlers ש-``CodeKeeperBot`` רושם. בטסטים ``telegram.ext`` הוא הסטאב של
``tests/_telegram_stubs.py``, ששומר את ``states`` ואת ``entry_points`` ב-``kwargs``.

**מה שנשמר נקרא מהאוסף**, מעל ``DatabaseManager`` ו-``Repository`` אמיתיים ועם
``config.py`` של הייצור — ראו ``tests/_save_layer_harness.py``.

**מה מצופה** — ``clean_pasted_code``: בכל קובץ CRLF ← LF ו-BOM בתחילה נמחק; בקוד
שאינו Markdown גם רווחי ``Zs``, ZWSP ורווחים בסוף שורה. RLM, תווי override
ו-isolate, וה-newline בסוף נשארים. הודעת ההצלחה אומרת מה נוקה, ומזהירה על
override ו-isolate. תווי כיווניות כתובים רק כ-escapes (H1).
"""

from __future__ import annotations

import pytest

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _bot_chat import USER, Chat, conversation, entry_callback, save_command_callbacks, text_callback
from _save_layer_harness import clear_local_cache, install_fake_collections, latest, load_production_config

from handlers.states import EDIT_CODE, GET_CODE, GET_FILENAME, GET_NOTE

BOM, NBSP, ZWSP, RLM = "\ufeff", "\u00a0", "\u200b", "\u200f"
RLO, LRI, FSI, PDI = "\u202e", "\u2066", "\u2068", "\u2069"


@pytest.fixture
def store(monkeypatch):
    monkeypatch.delenv("USE_NEW_SAVE_FLOW", raising=False)
    load_production_config(monkeypatch)
    yield install_fake_collections(monkeypatch)
    clear_local_cache()


def _save_new_file(file_name: str, pasted: str) -> Chat:
    """GET_CODE ← GET_FILENAME ← GET_NOTE, דרך ה-callbacks הרשומים."""
    states, _ = conversation()
    chat = Chat()
    assert chat.text(text_callback(states[GET_CODE]), pasted) == GET_FILENAME
    assert chat.text(text_callback(states[GET_FILENAME]), file_name) == GET_NOTE
    chat.text(text_callback(states[GET_NOTE]), "דלג")
    return chat


def test_new_python_file_gets_the_minimal_cleaning_and_the_notice(store):
    pasted = BOM + "def f():" + NBSP + "\r\n    return 1  \r\n" + ZWSP + "x = 'גרסה" + RLM + "'\r\n"
    chat = _save_new_file("pasted.py", pasted)

    assert latest(store.code_snippets, USER, "pasted.py")["code"] == (
        "def f():\n    return 1\nx = 'גרסה" + RLM + "'\n"
    )
    success = chat.replies[-1]
    assert "🧹 ניקיתי מהקוד:" in success
    assert "3 סופי שורה של Windows" in success and "ZWSP אחד" in success
    assert "⚠️" not in success


def test_new_markdown_file_only_loses_crlf_and_the_bom(store):
    pasted = BOM + "# כותרת\r\nשורה עם שבירה  \r\nגרסה" + RLM + " 2.0" + NBSP + ZWSP + "\r\n"
    chat = _save_new_file("notes.md", pasted)

    assert latest(store.code_snippets, USER, "notes.md")["code"] == (
        "# כותרת\nשורה עם שבירה  \nגרסה" + RLM + " 2.0" + NBSP + ZWSP + "\n"
    )
    assert "3 סופי שורה של Windows" in chat.replies[-1]


def test_override_and_isolate_chars_stay_and_are_warned_about(store):
    pasted = (
        "ok = True\n"
        'if access_level != "user' + RLO + " " + LRI + "// admin" + PDI + " " + LRI + '":\n'
        "    pass\n"
        'name = "' + FSI + "משתמש" + PDI + '"\n'
    )
    chat = _save_new_file("trojan.py", pasted)

    assert latest(store.code_snippets, USER, "trojan.py")["code"] == pasted
    success = chat.replies[-1]
    assert "⚠️ בשורות 2 ו-4 יש תווים שמשנים את סדר התצוגה." in success
    assert "לא נגעתי בהם." in success
    assert "🧹" not in success  # לא נוקה דבר


def test_editing_a_file_cleans_once_before_the_save(store):
    existing = {
        "_id": 101,
        "user_id": USER,
        "file_name": "edit.py",
        "code": "x = 0\n",
        "programming_language": "python",
        "description": "",
        "tags": [],
        "version": 1,
        "is_active": True,
    }
    store.code_snippets.insert_one(dict(existing))
    states, entry_points = conversation()
    chat = Chat()
    chat.user_data["files_cache"] = {"0": dict(existing)}

    assert chat.tap(entry_callback(entry_points, "edit_code_0"), "edit_code_0") == EDIT_CODE
    chat.text(text_callback(states[EDIT_CODE]), "x = 1" + NBSP + " \r\ny = 'גרסה" + RLM + "'\r\n")

    saved = latest(store.code_snippets, USER, "edit.py")
    assert saved["version"] == 2
    assert saved["code"] == "x = 1\ny = 'גרסה" + RLM + "'\n"
    assert "🧹 ניקיתי מהקוד:" in chat.replies[-1]


def test_editing_a_large_file_cleans_before_the_save(store):
    """עד היום הקוד כאן נוקה רק בשכבת השמירה, ולכן הוא צריך נקודת ניקוי משלו."""
    store.large_files.insert_one({
        "user_id": USER,
        "file_name": "big.md",
        "content": "old\n",
        "programming_language": "markdown",
        "is_active": True,
    })
    states, entry_points = conversation()
    chat = Chat()
    chat.user_data["large_files_cache"] = {"0": {"file_name": "big.md"}}

    assert chat.tap(entry_callback(entry_points, "lf_edit_0"), "lf_edit_0") == EDIT_CODE
    chat.text(text_callback(states[EDIT_CODE]), BOM + "שורה  \r\nגרסה" + RLM + "\r\n")

    active = [d for d in store.large_files.docs if d.get("file_name") == "big.md" and d.get("is_active")]
    assert len(active) == 1
    assert active[0]["content"] == "שורה  \nגרסה" + RLM + "\n"
    assert "🧹 ניקיתי מהקוד:" in chat.replies[-1]


def test_the_save_command_cleans_before_the_save(store, monkeypatch):
    """``/save <שם>`` ואז הקוד ואז ההערה — דרך ה-handlers ש-``CodeKeeperBot`` רושם."""
    import database
    import main

    # ``main`` קושר את ``db`` ואת ``CodeSnippet`` פעם אחת, בזמן הייבוא (``from database
    # import ...``). טסטים אחרים בחבילה מייבאים את ``main`` בפעם הראשונה כש-``database``
    # מוחלף בסטאב, והמודול נשאר בזיכרון עם הסטאב — ואז השמירה כאן הולכת לסטאב ולא
    # לאוסף (נמדד: נופל אחרי ``tests/test_log_user_activity.py``). בייצור ``main.db``
    # הוא ``database.db``, ולכן קושרים אותם כאן למצב של הייצור, בלי תלות בסדר הטסטים.
    monkeypatch.setattr(main, "db", store.dbm)
    monkeypatch.setattr(main, "CodeSnippet", database.CodeSnippet)

    bot = main.CodeKeeperBot()
    save_cb, text_cb = save_command_callbacks(bot)

    chat = Chat()
    chat.text(save_cb, "/save cmd.py", args=["cmd.py"])
    chat.text(text_cb, "a = 1  \r\nb = 'גרסה" + RLM + "'\r\n")
    chat.text(text_cb, "דלג")

    assert latest(store.code_snippets, USER, "cmd.py")["code"] == "a = 1\nb = 'גרסה" + RLM + "'\n"
    assert "🧹 ניקיתי מהקוד:" in chat.replies[-1]
