"""החלון של "הצג עוד" ו"הצג פחות" בתצוגת קובץ בבוט: כמה קוד נכנס בהודעה, ואיפה החלון הבא נגמר.

**הצעד נגזר ממה שנכנס בהודעה, ולא ממספר קבוע.** ההערה של הקובץ מוצגת בכותרת, וכשהיא ארוכה נשאר פחות מקום
לקוד. צעד של :data:`EXPANDED_VIEW_STEP` תווים עם חלון קצר ממנו היה מדלג על הקוד שביניהם, ו"הצג פחות" היה נעצר
לפני תחילת הקובץ.

המדידה ב-UTF-16, כמו ``split_message`` ב-``handlers/advisor_text.py``, ושם ההסבר למה.
"""

from __future__ import annotations

from html import escape as html_escape
from typing import Any, NamedTuple

from handlers.advisor_text import TELEGRAM_MAX_LENGTH, utf16_length, utf16_prefix

#: כמה תווים לכל היותר נוספים בלחיצה אחת.
EXPANDED_VIEW_STEP = 3500

_CUT_MARK = "…\n"


class CodeWindow(NamedTuple):
    """מה מוצג אחרי לחיצה. ``more_lines`` ו-``less_lines`` הם המספרים של הכפתורים, ו-0 פירושו בלי כפתור."""

    text: str
    end: int
    more_lines: int
    less_lines: int


def expanded_view_header(file_name: str, language: str, note: Any = None, is_large_file: bool = False) -> str:
    """הכותרת של "הצג עוד" / "הצג פחות": שם, שפה, ההערה, והציון שזה קובץ גדול — ב-HTML.

    **אותה מחרוזת מוצגת וגם נמדדת.** עד ינואר 2027 נמדדה כותרת בלי ההערה, והערה ארוכה הפילה את ההודעה.
    """
    note_line = f"\n📝 הערה: {html_escape(str(note))}\n" if note else "\n"
    large_note = "\n<i>זה קובץ גדול</i>\n" if is_large_file else ""
    return f"📄 <b>{html_escape(file_name)}</b> ({html_escape(language)}){note_line}{large_note}\n"


def code_window(code: str, boundary: int, header_html: str, *, forward: bool) -> CodeWindow:
    """החלון שאחרי לחיצה. ``boundary`` הוא המקום בקוד שבו נגמר מה שמוצג עכשיו.

    החלון החדש תמיד נוגע בישן או חופף לו, בשני הכיוונים.
    """
    room = _room(header_html)
    boundary = max(0, min(boundary, len(code)))
    end = _end_after(code, boundary, room) if forward else _end_before(code, boundary, room)
    start = end - _fitting_tail(code, end, room, room)
    return CodeWindow(
        text=code[start:end] if start == 0 else _CUT_MARK + code[start:end],
        end=end,
        more_lines=more_lines(code, end, header_html),
        less_lines=_line_count(code[_end_before(code, end, room):end]),
    )


def more_lines(code: str, end: int, header_html: str) -> int:
    """כמה שורות יוסיף "הצג עוד" למה שנגמר ב-``end``. 0 כשאין עוד קוד."""
    return _line_count(code[end:_end_after(code, end, _room(header_html))])


def _room(header_html: str) -> int:
    # הרצפה היא למקרה של הערה ישנה שארוכה בהרבה מהתקרה: בלעדיה הצעד היה אפס.
    used = utf16_length(f"{header_html}<pre><code>{_CUT_MARK}</code></pre>") + 10
    return max(1000, TELEGRAM_MAX_LENGTH - used)


def _end_after(code: str, start: int, room: int) -> int:
    return start + utf16_prefix(code[start:start + EXPANDED_VIEW_STEP], room)


def _end_before(code: str, end: int, room: int) -> int:
    """סוף החלון הקודם. לא לפני סוף החלון הראשון, שמתחיל בתחילת הקובץ."""
    return max(end - _fitting_tail(code, end, EXPANDED_VIEW_STEP, room), _end_after(code, 0, room))


def _fitting_tail(code: str, end: int, limit: int, room: int) -> int:
    """כמה תווים שנגמרים ב-``end`` נכנסים ב-``room``, ולכל היותר ``limit``."""
    return utf16_prefix(code[max(0, end - limit):end][::-1], room)


def _line_count(chunk: str) -> int:
    return chunk.count("\n") or (1 if chunk else 0)
