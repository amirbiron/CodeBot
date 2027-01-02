"""שיחה עם הבוט דרך ה-handlers הרשומים, בלי טלגרם: הודעה או לחיצה נכנסת, והתשובות נאספות.

``Chat.markup`` הוא המקלדת של העריכה האחרונה, ו-``Chat.button`` מוצא בה כפתור לפי תחילת הטקסט שלו.

``user_data`` נשמר בין ההודעות, כמו ב-PTB. בטסטים ``telegram.ext`` הוא הסטאב של ``tests/_telegram_stubs.py``,
ששומר את ``states`` ואת ``entry_points`` ב-``kwargs``.
"""

from __future__ import annotations

import asyncio
import itertools
import re
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import conversation_handlers as ch

USER = 7117
_update_ids = itertools.count(1)


class Message:
    def __init__(self, text: str, replies: List[str]):
        self.text = text
        self.caption = None
        self.entities = None
        self.document = None
        self.from_user = SimpleNamespace(id=USER, username="tester", first_name="T")
        self.chat_id = 1
        self.message_id = next(_update_ids)
        self._replies = replies

    async def reply_text(self, text, *args, **kwargs):
        self._replies.append(text)
        return SimpleNamespace(chat_id=1, message_id=next(_update_ids))


class Query:
    def __init__(self, data: str, replies: List[str], on_markup=lambda markup: None):
        self.data = data
        self._on_markup = on_markup
        self.from_user = SimpleNamespace(id=USER, username="tester", first_name="T")
        self.message = Message("", replies)
        self._replies = replies

    async def answer(self, *args, **kwargs):
        return None

    async def edit_message_text(self, text, *args, **kwargs):
        self._replies.append(text)
        self._on_markup(kwargs.get("reply_markup"))


class Chat:
    """שיחה אחת: ``user_data`` נשמר בין ההודעות, כמו ב-PTB."""

    def __init__(self):
        self.user_data: Dict[str, Any] = {}
        self.replies: List[str] = []
        self.markup: Any = None
        self.context = SimpleNamespace(
            user_data=self.user_data,
            chat_data={},
            bot_data={},
            args=[],
            bot=SimpleNamespace(),
            job_queue=SimpleNamespace(run_once=lambda *a, **k: None),
            application=SimpleNamespace(bot_data={}),
        )

    def _update(self, message=None, query=None):
        return SimpleNamespace(
            update_id=next(_update_ids),
            message=message,
            callback_query=query,
            effective_user=SimpleNamespace(id=USER, username="tester", first_name="T"),
            effective_chat=SimpleNamespace(id=1),
        )

    def text(self, handler, text: str, args: Optional[List[str]] = None):
        self.context.args = list(args or [])
        return asyncio.run(handler(self._update(message=Message(text, self.replies)), self.context))

    def tap(self, handler, data: str):
        query = Query(data, self.replies, lambda markup: setattr(self, "markup", markup))
        return asyncio.run(handler(self._update(query=query), self.context))

    def button(self, prefix: str):
        rows = self.markup.inline_keyboard if self.markup is not None else []
        found = [b for row in rows for b in row if b.text.startswith(prefix)]
        assert len(found) <= 1, [b.text for b in found]
        return found[0] if found else None


def conversation():
    conv = ch.get_save_conversation_handler()
    kwargs = getattr(conv, "kwargs", {})
    states = getattr(conv, "states", None) or kwargs["states"]
    entry_points = getattr(conv, "entry_points", None) or kwargs["entry_points"]
    return states, entry_points


def text_callback(handlers):
    """ה-callback של ה-MessageHandler במצב (ולא של CallbackQueryHandler שלצידו)."""
    found = [h.callback for h in handlers if type(h).__name__ == "MessageHandler"]
    assert len(found) == 1, found
    return found[0]


def entry_callback(entry_points, callback_data: str):
    """נקודת הכניסה שה-pattern שלה תופס את ה-callback_data."""
    for h in entry_points:
        pattern = getattr(h, "pattern", None) or getattr(h, "kwargs", {}).get("pattern")
        if pattern is not None and re.match(getattr(pattern, "pattern", pattern), callback_data):
            return h.callback
    raise AssertionError(f"אין נקודת כניסה ל-{callback_data}")


def save_command_callbacks(bot):
    """ה-callbacks של ``/save`` ושל הודעת טקסט, מה-handlers ש-``CodeKeeperBot`` רושם."""
    handlers = [args[0] for args, _kwargs in bot.application.handlers]
    save = next(
        h.callback for h in handlers
        if type(h).__name__ == "CommandHandler" and "save" in (getattr(h, "commands", None) or ())
    )
    texts = [
        h.callback for h in handlers
        if type(h).__name__ == "MessageHandler" and getattr(h.callback, "__name__", "") == "handle_text_message"
    ]
    assert save == bot.save_command
    assert texts, "אין MessageHandler רשום ל-handle_text_message"
    return save, texts[0]
