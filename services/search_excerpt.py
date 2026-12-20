"""הקטע שמוצג בכרטיס של תוצאה בחיפוש הגלובלי בעמוד הקבצים — במקום אחד, לכל סוגי החיפוש.

**העיקרון: מי שחיפש מילה רואה אותה בכרטיס, בתוך הקשר שאפשר לקרוא.** המנוע (``search_engine.py``) אומר
**איפה** ההתאמה (``MatchSpot``) ו**מה** לסמן (``Mark``), והקטע נבנה כאן, פעם אחת, רק לתוצאות של העמוד שמוצג
(``api_search_global`` ו-``api_semantic_search`` ב-``webapp/app.py``). עד דצמבר 2026 כל סוג בנה קטע משלו עוד
לפני המיון, ו-``api_search_global`` שמר ממנו רק את 200 התווים הראשונים — כך שמילה שמעליה עשר שורות ארוכות
לא הופיעה בכרטיס בכלל.

**קובץ Markdown** (לפי ``is_markdown_file``) מקבל קטע שבנוי מיחידות שלמות של המסמך: היחידה שבה ההתאמה —
פסקה, רשימה, טבלה, בלוק קוד, ציטוט, קופסת ``:::`` או ``!!!``, נוסחת ``$$`` — ואיתה יחידות שכנות שלמות, עד
``EXCERPT_TARGET_CHARS`` תווים. יחידה ארוכה מהתקציב מצטמצמת בלי להישבר (``_shrink``), ובמקום שבו הושמטו שורות
מופיע ``OMITTED``. הדפדפן מרנדר את הקטע באותו רינדור של כרטיסי "תיעוד".

**כל קובץ אחר** מקבל ``CODE_CONTEXT_LINES`` שורות מעל שורת ההתאמה ומתחתיה, שלמות. אותו קטע מקבל קובץ Markdown
שהפרסר מסרב לו, קובץ שהתקציב של התשובה כבר נגמר לפניו (``parse_allowed``), וקובץ שהיחידה שלו ארוכה מ-
``MAX_UNIT_CHARS`` גם אחרי הצמצום — עם ``source_reason`` שאומר למה.

**הפרסר הוא מופע משלו, ולא ``md_parser._MD``.** המפה ש-``_MD`` מחזירה לסוכן ב-MCP נשמרת מול אורקל של GitHub,
והתחביר שלה הוא CommonMark עם טבלאות ו-front matter. הכרטיס מרונדר ב-``MarkdownLiveRenderer``
(``webapp/static/js/live-preview.js``), והגבולות של הבלוקים צריכים להיות שלו: ``html`` כבוי, הפריסט ``default``
של markdown-it, קופסאות ``:::`` (``markdown-it-container``), אלרטים ``!!!`` (``markdown-it-admonition``),
נוסחאות ``$$`` (``md-math-plugin.js``), הערות שוליים (``markdown-it-footnote``) ו-``[[toc]]``
(``markdown-it-toc-done-right``). בלי זה, למשל, טבלה בסוף ``::: note`` בולעת את שורת ה-``:::`` הסוגרת כשורה
נוספת בטבלה, וקטע שנחתך לפיה מציג ``:::`` בתוך הטבלה. הכללים של ``:::``, ``!!!``, ``$$`` ו-``[[toc]]`` הועתקו כאן
מהמקור של התוספים שבדפדפן, שורה מול שורה — ``mdit_py_plugins`` נשען על תחביר אחר באלרטים — ו-
``tests/test_search_excerpt_block_oracle.py`` מריץ את אותם מסמכים ב-markdown-it של הדפדפן (``node_modules``)
ומשווה את טווחי השורות של כל בלוק.

**ההדגשה אינה כאן.** השרת שולח מה לסמן (``Mark``) ולא היסטים: אימוג'י הוא תו אחד בפייתון ושניים ב-JS, וטווח
שנספר בצד אחד זז בצד השני. הסימון נעשה בדפדפן ב-``window.TextHighlight``, אחרי הרינדור.

**ערוץ הכשל.** ``build_excerpt`` אינו זורק על תוכן: סירוב של הפרסר (קובץ ארוך מהתקרות, ``\\r`` בודד) הוא קטע של
מקור עם ``source_reason``. חריגה אחרת — באג, או חוזה של markdown-it שהשתנה — עולה הלאה.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Sequence, Tuple

from markdown_it import MarkdownIt
from markdown_it.common.utils import normalizeReference
from markdown_it.token import Token
from mdit_py_plugins.footnote import footnote_plugin

from services import md_parser
from services.doc_sections import InconsistentLineEndings, TooManyLines, TooManyTokens

#: התקציב של קטע במסמך Markdown, בתווים (נקודות קוד בפייתון, ולא בתים — ``BY-STACK/hebrew-source.md`` H6): עד
#: כאן מצטרפות יחידות שכנות, ויחידה ארוכה ממנו מצטמצמת. הגובה של החלון המכווץ בכרטיס הוא זה של כרטיס "תיעוד"
#: (``.rendered-clip.is-collapsed`` ב-``global_search.css``), ו"הצג הכל" פותח את מה שנשלח — לא את הסעיף ולא את
#: הקובץ. הערך הוכרע עם המשתמש (דצמבר 2026). בקטע של מקור — עד כמה מצטרפות השורות שאחרי השורה הראשונה של התאמה
#: שחוצה שורות (``_source_lines``).
EXCERPT_TARGET_CHARS = 1_500

#: כמה שורות מעל שורת ההתאמה ומתחתיה בקובץ שאינו מרונדר. הוכרע עם המשתמש (דצמבר 2026).
CODE_CONTEXT_LINES = 3

#: הסימן במקום שבו הושמטו שורות: מטבלה, מרשימה, מבלוק קוד ומתוך קופסה. בלעדיו טבלה מצומצמת נראית כמו הטבלה
#: המלאה. ובקטע של מקור — בקצה של שורה שנחתכה (``MAX_LINE_CHARS``), ואחרי התאמה שחוצה שורות וארוכה מהתקרה שלה
#: (``_source_lines``).
OMITTED = "⋯"

#: יחידה שארוכה מזה גם אחרי הצמצום — פסקה של עשרות אלפי תווים, פריט רשימה ענק, תרשים — לא נשלחת כמארקדאון:
#: הכרטיס מציג את המקור סביב ההתאמה (``source_reason`` = ``too_long``). **ערך שנבחר בלי הכרעת המשתמש**: הבריף
#: אומר שיחידה ארוכה אחת נשלחת שלמה, ולא אמר עד כמה. 20,000 תווים הם פי 13 מהתקציב — פסקה ארוכה מאוד עוד
#: נשלחת שלמה, וקובץ של שורה אחת בגודל מגה-בייט לא.
MAX_UNIT_CHARS = 20_000

#: שורה ארוכה מזה בקטע של מקור נחתכת: שורת ההתאמה — סביב ההתאמה, ושורה אחרת — בסופה, עם ``OMITTED`` בקצה
#: שנחתך. בלי זה קובץ JS ממוזער, שכולו שורה אחת, היה נשלח שלם בכל כרטיס. **ערך שנבחר בלי הכרעת המשתמש.**
MAX_LINE_CHARS = 2_000

#: סוגי הקופסאות של הרינדור בדפדפן — ``containerTypes`` ב-``webapp/static/js/live-preview.js``, באותו סדר.
#: ``tests/test_search_excerpt_block_oracle.py`` קורא את הרשימה משם ומשווה, כדי שסוג שנוסף שם לא יחסר כאן.
CONTAINER_TYPES: Tuple[str, ...] = (
    "details",
    "note",
    "tip",
    "warning",
    "important",
    "danger",
    "info",
    "success",
    "question",
    "example",
    "quote",
    "experimental",
    "deprecated",
    "todo",
    "abstract",
)

#: הסוגים של אלרט ``!!!``: ``live-preview.js`` מעביר ל-``markdown-it-admonition`` את ``containerTypes`` בלי
#: ``details``.
ADMONITION_TYPES: Tuple[str, ...] = tuple(t for t in CONTAINER_TYPES if t != "details")

#: ``placeholder`` של ``markdown-it-toc-done-right`` 4.2.0 (ברירת המחדל — ``live-preview.js`` לא קובע אחר), עם
#: ``^...$`` ו-``i`` כמו שהתוסף בונה אותו.
_TOC_PLACEHOLDER = re.compile(r"^(\$\{toc\}|\[\[?_?toc_?\]?\]|\$\<toc(\{[^}]*\})\>)$", re.IGNORECASE)

#: תווית של הפניה בתוך הקטע: ``[...]`` בלי סוגר מרובע לא-מוברח בפנים, עד 999 תווים (CommonMark, "link label").
_LABEL_RE = re.compile(r"\[((?:[^\[\]\\]|\\.){1,999})\]", re.DOTALL)

#: **מעבר שורה, כמו שהכרטיס מציג אותו: ``\r\n``, ``\r`` בודד או ``\n``.** זה מודל השורות של כל הקטע — מספרי
#: השורות ב-``MatchSpot``, השורות של קטע מקור, והיחידות של מסמך Markdown — ושל ``locate_match`` במנוע. ``\r`` בודד
#: הוא מעבר שורה גם בדפדפן (תקן HTML מנרמל אותו ל-``\n``) וגם ב-markdown-it; בלי המודל הזה קובץ ששורותיו נגמרות
#: ב-``\r`` בודד היה שורה אחת ארוכה, וההתאמה בו הייתה מחוץ לחיתוך של ``MAX_LINE_CHARS``. ו-``splitlines()`` אינו
#: המודל: הוא מפצל גם על ``\x0c``, ``\u2028`` ועוד, ש-markdown-it והדפדפן לא רואים בהם מעבר שורה, ואז מספרי השורות
#: של הקטע היו זזים מול אלה של הטוקנים. אותה תבנית, מאותה סיבה, יושבת ב-``services/mcp_analytics_service.py``.
_LINE_BREAK = re.compile(r"\r\n|\r|\n")


# --------------------------------------------------------------------------- כללי הבלוקים של הדפדפן


def _char(src: str, pos: int) -> str:
    """התו במקום ``pos``, או ``""`` מעבר לסוף — כמו ``src[pos]`` ב-JS, שמחזיר ``undefined`` ולא זורק."""
    return src[pos] if 0 <= pos < len(src) else ""


def _fenced_block_rule(kind: str, marker: str, validate):
    """כלל בלוק של קופסה מגודרת: ``markdown-it-container`` 4.0.0 (``kind="container"``) ו-
    ``markdown-it-admonition`` 1.0.4 (``kind="admonition"``) — שני התוספים בנויים אותו דבר, שורה מול שורה.

    ההבדלים בין השניים, כמו במקור: הקופסה נרשמת לפני ``fence`` ובודקת בסגירה הזחה של ארבעה רווחים; האלרט נרשם
    לפני ``code``, וגם הוא בודק אותה בסגירה. ב-``map`` של הטוקן שורת הסגירה אינה נכללת (כמו במקור), ולכן הסוף
    האמיתי, כולל השורה הסוגרת, נשמר ב-``meta["end"]``.
    """

    def rule(state, start_line: int, end_line: int, silent: bool) -> bool:
        src = state.src
        start = state.bMarks[start_line] + state.tShift[start_line]
        maximum = state.eMarks[start_line]
        if _char(src, start) != marker:
            return False
        pos = start + 1
        while pos <= maximum and _char(src, pos) == marker:
            pos += 1
        marker_count = pos - start
        if marker_count < 3:
            return False
        markup = src[start:pos]
        params = src[pos:maximum]
        if not validate(params):
            return False
        if silent:
            return True

        next_line = start_line
        auto_closed = False
        while True:
            next_line += 1
            if next_line >= end_line:
                break
            start = state.bMarks[next_line] + state.tShift[next_line]
            maximum = state.eMarks[next_line]
            if start < maximum and state.sCount[next_line] < state.blkIndent:
                break
            if _char(src, start) != marker:
                continue
            if state.sCount[next_line] - state.blkIndent >= 4:
                continue
            pos = start + 1
            while pos <= maximum and _char(src, pos) == marker:
                pos += 1
            if pos - start < marker_count:
                continue
            pos = state.skipSpaces(pos)
            if pos < maximum:
                continue
            auto_closed = True
            break

        old_parent = state.parentType
        old_line_max = state.lineMax
        state.parentType = kind
        state.lineMax = next_line

        token = state.push(f"{kind}_open", "div", 1)
        token.markup = markup
        token.block = True
        token.info = params
        token.map = [start_line, next_line]
        state.md.block.tokenize(state, start_line + 1, next_line)
        close = state.push(f"{kind}_close", "div", -1)
        close.block = True

        state.parentType = old_parent
        state.lineMax = old_line_max
        state.line = next_line + (1 if auto_closed else 0)
        token.meta = {"end": state.line, "closed": auto_closed}
        return True

    return rule


#: ``validate`` של הקופסאות ב-``live-preview.js``: ``^<type>\b\s*(.*)$`` בלי רישיות, על ``params.trim()`` — לכל
#: הסוגים יחד. ``re.ASCII``: ``\b`` ב-JS (בלי הדגל ``u``) מכיר רק אותיות לטיניות, ספרות וקו תחתון כתווי מילה, ובלעדיו
#: ``::: noteא`` היה קופסה בדפדפן ופסקה כאן.
_CONTAINER_PARAMS = re.compile(
    r"^(?:" + "|".join(re.escape(kind) for kind in CONTAINER_TYPES) + r")\b\s*(.*)$",
    re.IGNORECASE | re.ASCII,
)


def _container_validate(params: str) -> bool:
    """**כלל אחד לכל הסוגים, ולא כלל לכל סוג כמו בדפדפן — אותה תוצאה.** בדפדפן כל סוג הוא כלל משלו, כולם באותו
    מקום בשרשרת (לפני ``fence``) וכולם באותו מבנה; ושורה אחת יכולה להתאים רק לסוג אחד, כי ה-``\\b`` שאחרי השם
    מבדיל בין השמות. נמדד: חמישה-עשר כללים נפרדים עלו כאן פי שניים בזמן הפרסור של ציטוט מקונן עמוק, כי כל כלל נבדק
    בכל שורה וגם כמסיים של פסקה."""
    return _CONTAINER_PARAMS.match(params.strip()) is not None


def _admonition_validate(params: str) -> bool:
    """``validateDefault`` של ``markdown-it-admonition``: המילה הראשונה (``split(" ", 2)[0]``) היא אחד הסוגים."""
    return params.strip().split(" ", 2)[0] in ADMONITION_TYPES


def _find_closer(src: str, start: int, maximum: int) -> int:
    """``findCloser`` של ``md-math-plugin.js`` ברוחב 2: מיקום ה-``$$`` הסוגר, או -1. ``\\`` מדלג על התו שאחריו."""
    pos = start
    while pos < maximum:
        ch = src[pos]
        if ch == "\\":
            pos += 2
            continue
        if ch == "$" and pos + 1 < maximum and src[pos + 1] == "$":
            return pos
        pos += 1
    return -1


def _math_block(state, start_line: int, end_line: int, silent: bool) -> bool:
    """``mathBlock`` של ``webapp/static/js/md-math-plugin.js``: בלוק ``$$`` עד השורה של ה-``$$`` הסוגר.

    בלי סגירה אוטומטית בסוף המסמך, ושורה ריקה עוצרת: ``$$`` שלא נסגר הוא טקסט.
    """
    src = state.src
    pos = state.bMarks[start_line] + state.tShift[start_line]
    maximum = state.eMarks[start_line]
    if state.sCount[start_line] - state.blkIndent >= 4:
        return False
    if pos + 2 > maximum:
        return False
    if _char(src, pos) != "$" or _char(src, pos + 1) != "$":
        return False
    if pos + 2 < maximum and _char(src, pos + 2) == "$":
        return False

    start = pos + 2
    line = start_line
    line_end = maximum
    close = _find_closer(src, start, line_end)
    while close < 0:
        line += 1
        if line >= end_line:
            return False
        if state.isEmpty(line):
            return False
        if state.sCount[line] < state.blkIndent:
            return False
        line_end = state.eMarks[line]
        close = _find_closer(src, state.bMarks[line] + state.tShift[line], line_end)

    if state.skipSpaces(close + 2) < line_end:
        return False
    if line == start_line:
        content = src[start:close]
    else:
        content = (
            src[start:maximum] + "\n"
            + state.getLines(start_line + 1, line, state.sCount[start_line], True)
            + src[state.bMarks[line] + state.tShift[line]:close]
        )
    if not content.strip():
        return False
    if silent:
        return True
    state.line = line + 1
    token = state.push("math_block", "div", 0)
    token.content = content
    token.markup = "$$"
    token.map = [start_line, state.line]
    return True


def _toc_block(state, start_line: int, end_line: int, silent: bool) -> bool:
    """הכלל של ``markdown-it-toc-done-right``: שורה שהמילה הראשונה בה היא ``[[toc]]`` היא בלוק של שורה אחת."""
    line = state.src[state.bMarks[start_line] + state.tShift[start_line]:state.eMarks[start_line]]
    if not _TOC_PLACEHOLDER.match(line.split(" ")[0]):
        return False
    if silent:
        return True
    state.line = start_line + 1
    # שלושה טוקנים כמו בתוסף (``tocOpen``, ``tocBody``, ``tocClose``), כדי שהרמות יהיו שלו.
    token = state.push("toc_open", "nav", 1)
    token.map = [start_line, state.line]
    token = state.push("toc_body", "", 0)
    token.map = [start_line, state.line]
    state.push("toc_close", "nav", -1)
    return True


def _build_excerpt_parser() -> MarkdownIt:
    """המופע של הקטעים, בתחביר של הרינדור בדפדפן (ראו את ה-docstring של המודול).

    **הסדר בשרשרת הוא של הדפדפן**, כי הוא קובע מי זוכה בשורה: ``live-preview.js`` מתקין את
    ``markdown-it-admonition`` (לפני ``code``), ואחריו את הקופסאות — ``details`` ואחריה שאר הסוגים, כל אחת לפני
    ``fence`` ולכן אחרי הקודמת — ו-``md-math-plugin.js`` נרשם עוד קודם, לפני ``fence``, ולכן לפני כולן.
    ``markdown-it-footnote`` נרשם לפני ``reference``, ו-``[[toc]]`` לפני ``heading``.

    ``disable("inline")`` — כמו ב-``md_parser``: הגבולות של בלוקים אינם תלויים בפענוח שבתוך השורה, והכותרת
    נלקחת מ-``content`` הגולמי. התקרות הן של ``md_parser`` (``install_token_ceiling``, ``parse_tokens_capped``).

    **ופרסור החימום שבסוף אינו קישוט** — ``markdown-it`` מקמפל את השרשראות בשימוש הראשון, בלי מנעול
    (``CRITICAL-PATTERNS.md`` K15, וההסבר המלא ב-``md_parser._build_parser``). המסמך של החימום עובר בכל כלל
    שהוספנו, כדי שכל השרשראות יקומפלו לפני שהמופע מתפרסם.
    """
    md = MarkdownIt("js-default", {"html": False})
    md.block.ruler.before("fence", "math_block", _math_block,
                          {"alt": ["paragraph", "reference", "blockquote", "list"]})
    md.block.ruler.before("code", "admonition", _fenced_block_rule("admonition", "!", _admonition_validate),
                          {"alt": ["paragraph", "reference", "blockquote", "list"]})
    md.block.ruler.before("fence", "container", _fenced_block_rule("container", ":", _container_validate),
                          {"alt": ["paragraph", "reference", "blockquote", "list"]})
    md.use(footnote_plugin)
    md.block.ruler.before("heading", "toc", _toc_block, {"alt": ["paragraph", "reference", "blockquote"]})
    md.disable("inline")
    md_parser.install_token_ceiling(md)
    md.parse("# warm-up\n\n::: note\nא | ב\n--|--\n1 | 2\n:::\n\n!!! tip\n- x\n!!!\n\n$$\nx\n$$\n\n[[toc]]\n\n"
             "> q\n\n```\nc\n```\n\n[^1]: n\n")
    return md


#: ההצבה אטומית, והמופע מחומם לפני שהוא מתפרסם (``_build_excerpt_parser``).
_EXCERPT_MD = _build_excerpt_parser()


# --------------------------------------------------------------------------- מה המנוע מוסר


#: כמה טקסטים שונים, לכל היותר, מסומנים בקטע של Regex (``Mark.shown_in``).
MARK_TERMS_MAX = 10


@dataclass(frozen=True)
class Mark:
    """מה הדפדפן מסמן בקטע. ``mode``:

    - ``literal`` — כל מופע של כל אחד מ-``terms``, בלי רישיות (``TextHighlight``, כמו "תוכן").
    - ``words`` — כל אחד מ-``terms`` כמילה שלמה לפי הכלל של "טקסט" (``_token_search_terms`` ב-``search_engine.py``,
      והעותק בדפדפן ב-``webapp/static/js/utils/search-terms.js``).
    - ``none`` — בלי סימון ("חיפוש חכם", או "מטושטש" שמצא בשם הקובץ).

    ``pattern`` — של Regex: ה-``terms`` הם מה שהוא מוצא **בקטע עצמו**, ולא בקובץ (``shown_in``).
    """

    mode: str = "none"
    terms: Tuple[str, ...] = ()
    pattern: Optional["re.Pattern[str]"] = None

    def shown_in(self, text: str) -> "Mark":
        """הסימון של קטע ``text``, כמו שהוא נשלח — בשורות של הקטע.

        **Regex — מה שהוא מוצא בקטע**, עד ``MARK_TERMS_MAX`` טקסטים שונים. ההתאמות בקובץ כולו לא נשלחות: Regex
        כמו ``[\\s\\S]+`` מוצא את הקובץ כולו, וטקסט כזה היה נשלח שלם בתשובה — בזמן שהקטע עצמו מוגבל. והטקסט שהוא
        מוצא בקטע כתוב כמו הקטע, כך שאין מה להתאים. **כל סימון אחר — המונחים, עם מעבר שורה כמו בקטע**: הקטע מפצל
        לפי ``_LINE_BREAK`` ומחבר ב-``\\n``, ומונח עם ``\\r\\n`` בפנים — של "תוכן" או של "מטושטש" — לא היה נמצא בו.
        """
        if self.pattern is not None:
            found: List[str] = []
            for match in self.pattern.finditer(text):
                value = match.group()
                if value.strip() and value not in found:
                    found.append(value)
                    if len(found) >= MARK_TERMS_MAX:
                        break
            return Mark(self.mode, tuple(found))
        return Mark(self.mode, tuple(dict.fromkeys(_LINE_BREAK.sub("\n", term) for term in self.terms)))

    def to_json(self) -> Dict[str, object]:
        return {"mode": self.mode, "terms": list(self.terms)}


def split_lines(content: str) -> List[str]:
    """השורות של ``content`` לפי ``_LINE_BREAK``, בלי סימני מעבר השורה."""
    return _LINE_BREAK.split(content)


def _line_and_column(content: str, offset: int) -> Tuple[int, int]:
    """השורה (מ-0, לפי ``_LINE_BREAK``) והעמודה של תו ``offset`` (אינדקס פייתון, בנקודות קוד).

    ``offset`` שנוחת על ה-``\\n`` של ``\\r\\n`` שייך לשורה שה-``\\r`` שלפניו מסיים — בלי ההזזה, ``\\r`` שבסוף הטווח
    שנסרק היה נספר כמעבר שורה בודד. אחריה כל ``\\r\\n`` לפני ``offset`` שלם, ולכן מספר המעברים הוא ה-``\\n`` ועוד
    ה-``\\r`` שאין אחריו ``\\n``. ב-``str.count`` ולא בלולאה על ``_LINE_BREAK``: Regex ו"תוכן" מחשבים את המקום לכל
    קובץ שהתאים, עוד לפני החיתוך לעמוד.
    """
    offset = max(0, min(offset, len(content)))
    if 0 < offset < len(content) and content[offset] == "\n" and content[offset - 1] == "\r":
        offset -= 1
    line = (content.count("\n", 0, offset) + content.count("\r", 0, offset)
            - content.count("\r\n", 0, offset))
    line_start = max(content.rfind("\n", 0, offset), content.rfind("\r", 0, offset)) + 1
    return line, offset - line_start


@dataclass(frozen=True)
class MatchSpot:
    """איפה ההתאמה בקובץ: השורה הראשונה והאחרונה (אינדקס מ-0, לפי ``_LINE_BREAK``) והעמודה של תחילת ההתאמה
    בראשונה.

    ``column`` משמש רק לחיתוך שורה ארוכה סביב ההתאמה (``MAX_LINE_CHARS``). כשההתאמה חוצה שורות — נתח של "חיפוש חכם",
    או התאמה של Regex או של "תוכן" שיש בה מעבר שורה — ``last_line`` היא השורה שבה היא נגמרת.
    """

    first_line: int
    last_line: int
    column: int = 0

    @classmethod
    def at_offset(cls, content: str, offset: int) -> "MatchSpot":
        """המקום של תו ``offset`` בתוכן (אינדקס פייתון, בנקודות קוד)."""
        line, column = _line_and_column(content, offset)
        return cls(line, line, column)

    @classmethod
    def span(cls, content: str, start: int, end: int) -> "MatchSpot":
        """המקום של ההתאמה ``content[start:end]``: מהשורה של התו הראשון שלה עד השורה של התו האחרון."""
        first, column = _line_and_column(content, start)
        last = _line_and_column(content, end - 1)[0] if end - 1 > start else first
        return cls(first, max(first, last), column)

    @classmethod
    def at_line(cls, line: int, column: int = 0) -> "MatchSpot":
        return cls(line, line, column)


def line_of_splitline(content: str, number: int) -> int:
    """השורה לפי ``_LINE_BREAK`` (מ-0) של שורה ``number`` (מ-1) בספירה של ``str.splitlines()``.

    הנתחים של "חיפוש חכם" נספרים ב-``splitlines()`` (``services/chunking_service.py``), שמפצל גם על מעבר דף, על
    U+2028 ועוד. הקטע סופר לפי ``_LINE_BREAK``, ובלי התרגום קטע של נתח שאחרי תו כזה היה זז.
    """
    offset = 0
    for index, line in enumerate(content.splitlines(keepends=True), start=1):
        if index >= number:
            break
        offset += len(line)
    return _line_and_column(content, offset)[0]


# --------------------------------------------------------------------------- היחידות של המסמך


@dataclass
class _Unit:
    """יחידה במסמך: ``start``–``end`` שורות (מ-0, ``end`` לא כולל). ``kind`` הוא סוג הבלוק, ו-``children`` — הפריטים
    של רשימה, או הבלוקים שבתוך קופסה וציטוט. ``gap`` — שורות שאינן ריקות ואין להן טוקן: הגדרת קישור, הגדרת הערת
    שוליים (הטוקנים שלה עוברים לסוף המסמך, או נמחקים כשאין הפניה אליה)."""

    kind: str
    start: int
    end: int
    token: Optional[Token] = None
    children: List["_Unit"] = field(default_factory=list)


def _block_units(tokens: Sequence[Token]) -> List[_Unit]:
    """עץ היחידות מתוך הטוקנים: יחידה לכל טוקן פתיחה או טוקן בלוק בודד שיש לו ``map``, תחת היחידה שפתוחה סביבו."""
    roots: List[_Unit] = []
    stack: List[Tuple[Token, Optional[_Unit]]] = []

    def attach(unit: _Unit) -> None:
        for _token, parent in reversed(stack):
            if parent is not None:
                parent.children.append(unit)
                return
        roots.append(unit)

    for token in tokens:
        if token.nesting == 1:
            unit = None
            if token.map is not None:
                end = token.map[1]
                if isinstance(token.meta, dict) and "end" in token.meta:
                    end = token.meta["end"]
                unit = _Unit(token.type[:-len("_open")], token.map[0], end, token)
                attach(unit)
            stack.append((token, unit))
        elif token.nesting == -1:
            if stack:
                stack.pop()
        elif token.block and token.map is not None and token.type != "inline":
            attach(_Unit(token.type, token.map[0], token.map[1], token))
    return roots


def _with_gaps(units: List[_Unit], start: int, end: int, lines: Sequence[str]) -> List[_Unit]:
    """היחידות בין ``start`` ל-``end``, ממוינות, ועוד יחידת ``gap`` לכל רצף של שורות לא ריקות שאף יחידה לא מכסה."""
    ordered = sorted(units, key=lambda u: u.start)
    out: List[_Unit] = []
    cursor = start

    def add_gaps(upto: int) -> None:
        line = cursor
        while line < upto:
            if lines[line].strip():
                gap_start = line
                while line < upto and lines[line].strip():
                    line += 1
                out.append(_Unit("gap", gap_start, line))
            else:
                line += 1

    for unit in ordered:
        if unit.start >= cursor:
            add_gaps(unit.start)
        out.append(unit)
        cursor = max(cursor, unit.end)
    add_gaps(end)
    return out


def _list_items(unit: _Unit) -> List[_Unit]:
    """הפריטים של רשימה, כל אחד עד תחילת הבא — כך שגם השורות הריקות שביניהם שייכות לפריט."""
    items = sorted((c for c in unit.children if c.kind == "list_item"), key=lambda u: u.start)
    out = []
    for index, item in enumerate(items):
        end = items[index + 1].start if index + 1 < len(items) else unit.end
        out.append(_Unit("list_item", item.start, end, item.token, item.children))
    return out


def _chars(lines: Sequence[str]) -> int:
    return sum(len(line) for line in lines) + max(0, len(lines) - 1)


def _index_of(units: Sequence[_Unit], line: int) -> int:
    """האינדקס של היחידה שמכילה את ``line``, או של הראשונה שאחריה, או של האחרונה."""
    for index, unit in enumerate(units):
        if unit.start <= line < unit.end:
            return index
        if unit.start > line:
            return index
    return len(units) - 1


def _grow(units: Sequence[_Unit], anchor: int, size_of, budget: int, used: int) -> Tuple[int, int]:
    """מרחיב את ``anchor`` ביחידות שלמות, לסירוגין מעל ומתחת, כל עוד הסכום ב-``budget``.

    ``size_of(a, b)`` — כמה תווים מוסיפה ההרחבה לטווח ``a``–``b`` (אינדקסים כוללים). צד שהיחידה הבאה בו לא נכנסת
    נעצר: הקטע רציף, ולא מדלגים על יחידה גדולה אל קטנה שאחריה.
    """
    first = last = anchor
    up = down = True
    while up or down:
        if up:
            if first > 0 and used + size_of(first - 1, first - 1) <= budget:
                used += size_of(first - 1, first - 1)
                first -= 1
            else:
                up = False
        if down:
            if last + 1 < len(units) and used + size_of(last + 1, last + 1) <= budget:
                used += size_of(last + 1, last + 1)
                last += 1
            else:
                down = False
    return first, last


def _fence_closes(line: str, markup: str) -> bool:
    """האם ``line`` סוגרת גדר שנפתחה ב-``markup``: עד שלושה רווחים, לפחות אותו אורך מאותו תו, ורק רווחים אחריו."""
    rest = line[min(3, len(line) - len(line.lstrip(" "))):].rstrip(" \t")
    return bool(markup) and len(rest) >= len(markup) and set(rest) == {markup[0]}


def _omitted_row(line: str) -> str:
    """שורת ``OMITTED`` לטבלה: באותה הזחה, עם קו אנכי כמו השורה שלידה, כדי שתהיה שורה ולא פסקה."""
    indent = line[:len(line) - len(line.lstrip(" "))]
    return f"{indent}| {OMITTED} |"


def _quote_prefix(line: str) -> str:
    """הקידומת של שורה בציטוט (``> `` עם ההזחה שלפניו) — לשורת ``OMITTED`` בתוך ציטוט."""
    match = re.match(r"^ {0,3}>[ \t]?", line)
    return match.group(0) if match else "> "


def _pick(lines: Sequence[str], parts: Sequence[Tuple[int, int]], match_line: int, budget: int,
          marker_lines) -> List[str]:
    """בוחר מתוך ``parts`` (טווחי שורות רציפים, לפי הסדר) את מה שסביב ``match_line`` עד ``budget``, ומחזיר את
    השורות עם ``marker_lines`` במקום כל רצף שהושמט בהתחלה ובסוף."""
    units = [_Unit("part", a, b) for a, b in parts]
    anchor = _index_of(units, match_line)

    def size_of(a: int, b: int) -> int:
        return _chars(lines[units[a].start:units[b].end]) + 1

    first, last = _grow(units, anchor, size_of, budget, size_of(anchor, anchor))
    out: List[str] = []
    if first > 0:
        out.extend(marker_lines)
    out.extend(lines[units[first].start:units[last].end])
    if last < len(units) - 1:
        out.extend(marker_lines)
    return out


def _shrink(unit: _Unit, lines: Sequence[str], match_line: int, budget: int) -> List[str]:
    """השורות של ``unit`` — שלמה כשהיא בתקציב, ואחרת מצומצמת סביב ``match_line`` בלי להישבר:

    - **טבלה** — שורת הכותרות, שורת המפריד, והשורות שסביב ההתאמה.
    - **רשימה** — פריטים שלמים סביב הפריט של ההתאמה. ברשימה ממוספרת הפריט הראשון שנשאר שומר על המספר שלו, ולכן
      הרשימה ממשיכה ממנו. ``OMITTED`` הוא פסקה בין שורות ריקות, ולכן הוא מפריד בין שתי רשימות ולא פריט.
    - **בלוק קוד** — שורות שלמות בתוך הגדר, עם אותה שורת פתיחה (ובה השפה). גדר שלא נסגרה בתוך מה שנשאר מקבלת
      שורת סגירה באותו סימן. תרשים Mermaid אינו מצטמצם.
    - **קופסה (``:::``, ``!!!``) וציטוט** — הבלוקים שבתוכם, שלמים, סביב הבלוק של ההתאמה. בקופסה, הבלוק של ההתאמה
      מצטמצם בעצמו לפי אותם כללים; בציטוט הוא נשאר שלם, כי לכל שורה שלו יש קידומת.
    - כל השאר — פסקה, כותרת, נוסחה — שלם.
    """
    own = list(lines[unit.start:unit.end])
    while own and not own[-1].strip():
        own.pop()
    if _chars(own) <= budget:
        return own

    if unit.kind == "table" and unit.end - unit.start > 2:
        head = list(lines[unit.start:unit.start + 2])
        rows = [(n, n + 1) for n in range(unit.start + 2, unit.end) if lines[n].strip()]
        if not rows:
            return own
        return head + _pick(lines, rows, max(match_line, unit.start + 2), budget - _chars(head) - 1,
                            [_omitted_row(lines[unit.start])])

    if unit.kind in ("bullet_list", "ordered_list"):
        items = _list_items(unit)
        if len(items) < 2:
            return own
        picked = _pick(lines, [(i.start, i.end) for i in items], match_line, budget, ["", OMITTED, ""])
        while picked and not picked[0].strip():
            picked.pop(0)
        while picked and not picked[-1].strip():
            picked.pop()
        return picked

    if unit.kind == "fence" and unit.token is not None:
        info = (unit.token.info or "").strip().split(" ", 1)[0].lower()
        markup = unit.token.markup or ""
        closed = unit.end - unit.start >= 2 and _fence_closes(lines[unit.end - 1], markup)
        body_end = unit.end - 1 if closed else unit.end
        if info == "mermaid" or body_end - (unit.start + 1) < 2:
            return own
        opening = lines[unit.start]
        indent = opening[:len(opening) - len(opening.lstrip(" "))]
        closing = lines[unit.end - 1] if closed else indent + markup
        body = [(n, n + 1) for n in range(unit.start + 1, body_end)]
        inner = _pick(lines, body, min(max(match_line, unit.start + 1), body_end - 1),
                      budget - len(opening) - len(closing) - 2, [OMITTED])
        return [opening] + inner + [closing]

    if unit.kind in ("container", "admonition") and unit.token is not None:
        closed = bool(isinstance(unit.token.meta, dict) and unit.token.meta.get("closed"))
        body_end = unit.end - 1 if closed else unit.end
        children = _with_gaps(unit.children, unit.start + 1, body_end, lines)
        if not children:
            return own
        opening = lines[unit.start]
        closing_lines = [lines[unit.end - 1]] if closed else []
        inner_budget = budget - len(opening) - _chars(closing_lines) - 2
        inner = _select(children, lines, match_line, inner_budget, ["", OMITTED, ""], recurse=True)
        return [opening] + inner + closing_lines

    if unit.kind == "blockquote" and unit.children:
        children = _with_gaps(unit.children, unit.start, unit.end, lines)
        prefix = _quote_prefix(lines[unit.start])
        return _select(children, lines, match_line, budget, [prefix.rstrip(), prefix + OMITTED, prefix.rstrip()],
                       recurse=False)

    return own


def _select(units: List[_Unit], lines: Sequence[str], match_line: int, budget: int, marker_lines,
            *, recurse: bool) -> List[str]:
    """הבלוקים שבתוך קופסה או ציטוט: הבלוק של ההתאמה (מצומצם כשצריך ו-``recurse``), ושכנים שלמים עד ``budget``."""
    anchor = _index_of(units, match_line)
    anchor_lines = (_shrink(units[anchor], lines, match_line, budget) if recurse
                    else _trimmed(lines[units[anchor].start:units[anchor].end]))

    def size_of(a: int, b: int) -> int:
        if a < anchor:
            return _chars(lines[units[a].start:units[a + 1].start]) + 1
        return _chars(lines[units[b - 1].end:units[b].end]) + 1

    first, last = _grow(units, anchor, size_of, budget, _chars(anchor_lines))
    out: List[str] = []
    if first > 0:
        out.extend(marker_lines)
    out.extend(lines[units[first].start:units[anchor].start])
    out.extend(anchor_lines)
    out.extend(lines[units[anchor].end:units[last].end])
    if last < len(units) - 1:
        out.extend(marker_lines)
    return out


def _trimmed(lines: Sequence[str]) -> List[str]:
    out = list(lines)
    while out and not out[-1].strip():
        out.pop()
    return out


# --------------------------------------------------------------------------- הקטע


@dataclass(frozen=True)
class Excerpt:
    """הקטע של כרטיס, כמו שהוא נשלח (``to_json``).

    - ``kind`` — ``markdown`` (הכרטיס המרונדר) או ``code``. ההכרעה בשרת, לפי ``is_markdown_file``.
    - ``render`` — ``True`` כש-``text`` הוא מארקדאון לרינדור; ``False`` כשהוא מקור בשורות שלמות.
    - ``text`` — הקטע עצמו.
    - ``definitions`` — הגדרות קישור (``[ref]: ...``) שהקטע משתמש בהן ושמחוץ לו. הדפדפן מוסיף אותן לרינדור בלבד,
      ולא למקור שמוצג כשההתאמה לא נראית ברינדור.
    - ``heading`` — הכותרת של הסעיף, גולמית מהמקור; ריקה כשהיא כבר בתוך הקטע או כשאין.
    - ``source_reason`` — למה קובץ Markdown מוצג כמקור: ``parser_refused``, ``budget`` או ``too_long``.
    """

    kind: str
    render: bool
    text: str
    mark: Mark
    definitions: str = ""
    heading: str = ""
    source_reason: Optional[str] = None

    def to_json(self) -> Dict[str, object]:
        out: Dict[str, object] = {"kind": self.kind, "text": self.text, "mark": self.mark.to_json()}
        if self.kind == "markdown":
            out.update({
                "render": self.render,
                "definitions": self.definitions,
                "heading": self.heading,
                "source_reason": self.source_reason,
            })
        return out


def _cut_line(line: str, column: Optional[int]) -> str:
    """שורה ארוכה מ-``MAX_LINE_CHARS``: חלון סביב ``column`` (שורת ההתאמה) או תחילת השורה, עם ``OMITTED`` בקצוות."""
    if len(line) <= MAX_LINE_CHARS:
        return line
    if column is None:
        return line[:MAX_LINE_CHARS] + OMITTED
    start = max(0, min(column - MAX_LINE_CHARS // 3, len(line) - MAX_LINE_CHARS))
    end = start + MAX_LINE_CHARS
    return (OMITTED if start > 0 else "") + line[start:end] + (OMITTED if end < len(line) else "")


def _source_lines(content: str, spot: Optional[MatchSpot]) -> str:
    """הקטע של מקור: ``CODE_CONTEXT_LINES`` שורות מעל ההתאמה ומתחתיה, או ראש הקובץ כשאין מקום.

    **בהתאמה שחוצה שורות, השורה הראשונה שלה מוצגת תמיד, והשורות שאחריה מצטרפות כל עוד הסכום נכנס ב-
    ``EXCERPT_TARGET_CHARS``.** השורה הראשונה נחתכת כמו כל שורה (``MAX_LINE_CHARS``, סביב ההתאמה) ולא לפי התקרה:
    שורת התאמה של כמה שורות לא מוצגת קצרה יותר משורת התאמה של שורה אחת. ולכן התקרה היא על השורות שמצטרפות, ולא
    על אורך הקטע. בלי התקרה Regex כמו ``[\\s\\S]+`` היה שולח בכל כרטיס את הקובץ כולו. כשההתאמה ארוכה מזה, אחרי מה
    שנכנס בא ``OMITTED``, ולא שורות ההקשר — הן לא אחרי ההתאמה אלא באמצעה.
    """
    lines = split_lines(content)
    cut = False
    if spot is None:
        first, last, match_line, column = 0, min(len(lines), 2 * CODE_CONTEXT_LINES + 1) - 1, None, None
    else:
        match_line = min(spot.first_line, len(lines) - 1)
        last_line = min(max(spot.last_line, match_line), len(lines) - 1)
        end = match_line
        used = min(len(lines[match_line]), MAX_LINE_CHARS)
        while end < last_line and used + 1 + min(len(lines[end + 1]), MAX_LINE_CHARS) <= EXCERPT_TARGET_CHARS:
            end += 1
            used += 1 + min(len(lines[end]), MAX_LINE_CHARS)
        cut = end < last_line
        first = max(0, match_line - CODE_CONTEXT_LINES)
        last = end if cut else min(len(lines) - 1, last_line + CODE_CONTEXT_LINES)
        column = spot.column
    out = [_cut_line(lines[number], column if number == match_line else None) for number in range(first, last + 1)]
    if cut:
        out.append(OMITTED)
    return "\n".join(out)


def _heading_text(token: Token, tokens: Sequence[Token]) -> str:
    """טקסט הכותרת כמו שהוא במקור (ה-``content`` של טוקן ה-``inline`` שאחרי הפתיחה), בשורה אחת."""
    index = tokens.index(token)
    following = tokens[index + 1] if index + 1 < len(tokens) else None
    if following is None or following.type != "inline":
        return ""
    return " ".join(part.strip() for part in following.content.strip().split("\n"))


def _definitions(text: str, references: Dict[str, dict]) -> str:
    """הגדרות קישור לכל תווית ב-``text`` שמוגדרת במסמך (``references``) ואינה מוגדרת בקטע עצמו.

    בלעדיהן ``[טקסט][ref]`` מרונדר כטקסט עם סוגריים. התווית נכתבת כמו שהיא בקטע, כדי שהדפדפן ינרמל אותה בדיוק
    כמו את ההפניה; הכתובת והכותרת — כמו שהפרסר קרא אותן (``env["references"]``). ``^`` בתחילת התווית הוא הערת
    שוליים, ולא הפניה.

    **מה מוגדר בקטע נקבע בפרסור של הקטע עצמו**, באותו מופע שמחקה את הדפדפן — ולא לפי טווח השורות שהקטע נלקח
    ממנו. הגדרה שהייתה בטווח יכולה לא להיות בקטע: למשל בתוך פריט רשימה או בלוק בקופסה שהצמצום השמיט
    (``_shrink``). סירוב של הפרסר לקטע — רק כשהקטע עצמו גדול כמו התקרות — נחשב כקטע בלי הגדרות משלו: כל תווית
    מקבלת הגדרה, והגדרה כפולה אינה משנה את הרינדור, כי הראשונה קובעת (``reference`` ב-markdown-it) ושתיהן מהמסמך.
    """
    try:
        own_env: dict = {}
        md_parser.parse_tokens_capped(_EXCERPT_MD, text, own_env)
        own: Dict[str, dict] = own_env.get("references") or {}
    except (InconsistentLineEndings, TooManyLines, TooManyTokens):
        own = {}
    out: List[str] = []
    seen = set()
    for match in _LABEL_RE.finditer(text):
        label = match.group(1)
        if label.startswith("^") or "\n\n" in label:
            continue
        key = normalizeReference(label)
        ref = references.get(key)
        if not ref or key in seen or key in own:
            continue
        seen.add(key)
        title = ref.get("title") or ""
        line = f"[{label}]: <{ref.get('href', '')}>"
        if title:
            line += ' "' + title.replace("\\", "\\\\").replace('"', '\\"') + '"'
        out.append(line)
    return "\n".join(out)


def _markdown_excerpt(content: str, spot: Optional[MatchSpot], mark: Mark) -> Excerpt:
    try:
        env: dict = {}
        tokens = md_parser.parse_tokens_capped(_EXCERPT_MD, content, env)
    except (InconsistentLineEndings, TooManyLines, TooManyTokens):
        return Excerpt("markdown", False, _source_lines(content, spot), mark, source_reason="parser_refused")

    # ``\r`` בודד כבר נדחה בפרסור (``InconsistentLineEndings``), ולכן השורות כאן הן השורות של הטוקנים.
    lines = split_lines(content)
    if lines and lines[0].startswith("\ufeff"):
        lines[0] = lines[0][1:]
    roots = _with_gaps(_block_units(tokens), 0, len(lines), lines)
    if not roots:
        return Excerpt("markdown", True, "", mark)

    match_line = 0 if spot is None else min(spot.first_line, len(lines) - 1)
    anchor = _index_of(roots, match_line)
    if spot is not None and spot.last_line > spot.first_line:
        # התאמה שחוצה שורות — נתח של "חיפוש חכם", או Regex ו"תוכן" שיש בהם מעבר שורה: היחידות שהיא מכסה, עד
        # התקציב — ולא יחידה אחת ושכניה.
        last_anchor = _index_of(roots, min(spot.last_line, len(lines) - 1))
        while last_anchor > anchor and _chars(lines[roots[anchor].start:roots[last_anchor].end]) > EXCERPT_TARGET_CHARS:
            last_anchor -= 1
    else:
        last_anchor = anchor

    if last_anchor > anchor:
        anchor_lines = _trimmed(lines[roots[anchor].start:roots[last_anchor].end])
    else:
        anchor_lines = _shrink(roots[anchor], lines, match_line, EXCERPT_TARGET_CHARS)
    if _chars(anchor_lines) > MAX_UNIT_CHARS:
        return Excerpt("markdown", False, _source_lines(content, spot), mark, source_reason="too_long")

    # ``_grow`` מרחיב מיחידה אחת. כשהעוגן הוא כמה יחידות (התאמה שחוצה שורות), הן נספרות כיחידה אחת.
    view = roots[:anchor] + [_Unit("anchor", roots[anchor].start, roots[last_anchor].end)] + roots[last_anchor + 1:]

    def size_of(a: int, b: int) -> int:
        # ``a == b`` תמיד (``_grow``): מעל העוגן — מתחילת היחידה עד תחילת זו שאחריה, כולל השורות הריקות
        # שביניהן; מתחתיו — מסוף זו שלפניה עד סופה.
        if a < anchor:
            return _chars(lines[view[a].start:view[a + 1].start]) + 1
        return _chars(lines[view[b - 1].end:view[b].end]) + 1

    first, last = _grow(view, anchor, size_of, EXCERPT_TARGET_CHARS, _chars(anchor_lines))
    start = view[first].start
    end = view[last].end
    out = list(lines[start:view[anchor].start]) + anchor_lines + list(lines[view[anchor].end:end])
    while out and not out[0].strip():
        out.pop(0)
    text = "\n".join(_trimmed(out))

    heading = ""
    for unit in reversed(roots[:anchor + 1]):
        if unit.kind == "heading" and unit.token is not None and unit.start <= match_line:
            if not (start <= unit.start < end):
                heading = _heading_text(unit.token, tokens)
            break

    return Excerpt("markdown", True, text, mark,
                   definitions=_definitions(text, env.get("references") or {}),
                   heading=heading)


#: כמה זמן, בשניות, תשובה אחת של החיפוש מוציאה על בניית קטעים מרונדרים. **התקרה היא על כל התשובה, ולא על
#: קובץ:** הפרסר הוא פייתון טהור, ותחת gevent אין מי שירוץ במקביל אליו — כל ה-worker מחכה. קובץ אחד חסום
#: בתקרות של ``md_parser`` (``MAX_LINES``, ``MAX_TOKENS``), אבל בעמוד יש כמה תוצאות — כמה שהבקשה מבקשת, עד
#: התקרה של ``limit`` ב-``api_search_global``. אחרי התקרה
#: כל קובץ Markdown שנשאר בעמוד מקבל קטע של מקור (``source_reason`` = ``budget``). פרסור שהתחיל אינו נקטע, ולכן
#: הזמן הגרוע של תשובה הוא התקרה ועוד פרסור גרוע אחד.
#:
#: נמדד ב-20.12.2026 (Python 3.13, markdown-it-py 4.2.0, ``time.process_time``) בסקריפט של ה-PR, על הקלטים
#: העוינים של ``scripts/measure_md_parse_cost.py``: הגרוע הוא ציטוט מקונן עם טבלה — 0.47 שניות במופע של הקטעים,
#: מול 0.39 ב-``md_parser._MD`` באותה מכונה. קבצי Markdown אמיתיים בריפו, עד 140KB: 9–42 אלפיות לפרסור, כלומר עשר
#: תוצאות בעמוד (ברירת המחדל) הן עשירית שנייה, והתקרה נוגעת רק בעמודים של קבצים ענקיים או עוינים.
#: **ערך שנבחר בלי הכרעת המשתמש.**
EXCERPT_PARSE_BUDGET_SECONDS = 1.0


class ExcerptBudget:
    """התקציב של תשובה אחת (``EXCERPT_PARSE_BUDGET_SECONDS``): ``build`` בונה קטע, ומוסיף לחשבון את הזמן של קטע
    מארקדאון. כשהתקציב נגמר, קבצי Markdown מקבלים קטע של מקור. מופע חדש לכל תשובה."""

    def __init__(self, seconds: float = EXCERPT_PARSE_BUDGET_SECONDS) -> None:
        self.seconds = seconds
        self.spent = 0.0

    def build(self, content: str, *, markdown: bool, spot: Optional[MatchSpot], mark: Mark) -> Excerpt:
        if not markdown:
            return build_excerpt(content, markdown=False, spot=spot, mark=mark)
        started = time.perf_counter()
        try:
            return build_excerpt(content, markdown=True, spot=spot, mark=mark,
                                 parse_allowed=self.spent < self.seconds)
        finally:
            self.spent += time.perf_counter() - started


def build_excerpt(content: str, *, markdown: bool, spot: Optional[MatchSpot], mark: Mark,
                  parse_allowed: bool = True) -> Excerpt:
    """הקטע של תוצאה אחת.

    :param content: כל התוכן של הקובץ.
    :param markdown: ההכרעה של ``is_markdown_file``.
    :param spot: איפה ההתאמה, או ``None`` — ואז ראש הקובץ (למשל "מטושטש" שמצא בשם הקובץ).
    :param mark: מה הדפדפן יסמן.
    :param parse_allowed: ``False`` כשהתקציב של התשובה לפרסור נגמר (``api_search_global``): קובץ Markdown מקבל
        קטע של מקור, עם ``source_reason="budget"``.

    הסימון שחוזר הוא של הקטע שנבנה (``Mark.shown_in``), ולא של הקובץ.
    """
    if not markdown:
        excerpt = Excerpt("code", False, _source_lines(content, spot), mark)
    elif not parse_allowed:
        excerpt = Excerpt("markdown", False, _source_lines(content, spot), mark, source_reason="budget")
    else:
        excerpt = _markdown_excerpt(content, spot, mark)
    return replace(excerpt, mark=excerpt.mark.shown_in(excerpt.text))
