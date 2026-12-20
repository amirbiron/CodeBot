"""טסטים ל-``services/md_parser.py`` — שש ההכרעות שהתוכנית קבעה, והתקרות של #3391.

**למה קריאה ישירה לפונקציה ולא דרך ממשק ה-MCP.** הכלל בפרויקט הוא
שטסט עובר דרך אותו ממשק כמו הצרכן. כשהקובץ הזה נכתב לא היה צרכן; מאז
#3428 יש אחד — ``docs_handlers`` — והטסטים שעוברים דרכו, בתצורת הייצור,
יושבים ב-``tests/test_mcp_docs_handlers.py`` וב-``tests/test_mcp_read_batch.py``.
כאן נשארות הטענות על הפונקציה הטהורה עצמה: היכן בדיוק נעצרים, מה החריגה
נושאת, ואיזה מצב חי על המופע המשותף.

**וכל טענה כאן נמדדה בהרצה**, ולא נגזרה מקריאת הקוד של
``markdown-it-py``. ההפניות למקור הן לפי שם מודול ופונקציה ולא לפי
מספר שורה.
"""

import re
import sys
from pathlib import Path

import pytest
from markdown_it import MarkdownIt

from services import doc_sections, md_parser

_REPO = Path(__file__).resolve().parents[1]


# ════════════════════════════════════════════════════════════════════
# הכרעה 1 — רק ``token.level == 0`` נכנס למפה
# ════════════════════════════════════════════════════════════════════

_CONTAINERS = """## אמיתית א

טקסט

> ## בתוך ציטוט

- ## בתוך פריט רשימה

## אמיתית ב

סוף
"""


def test_a_heading_inside_a_container_is_not_a_section():
    """כותרת בתוך ציטוט או פריט רשימה מזוהה ככותרת ואינה סעיף במפה.

    נמדד ב-``markdown-it-py``: ברמת המסמך ``token.level`` הוא ``0``,
    בתוך ציטוט ``1``, ובתוך פריט רשימה ``2``.
    """
    doc = md_parser.parse_document(_CONTAINERS)
    assert [s.title for s in doc.sections] == ["אמיתית א", "אמיתית ב"]


def test_the_container_does_not_cut_the_range_of_the_section_around_it():
    """זו הטענה שהמוטציה מפילה, ולא רק הספירה.

    הסעיף "אמיתית א" חייב להימשך עד הכותרת הבאה **ברמת המסמך**. אילו
    הכותרות שבתוך המכלים היו נכנסות למפה, ``_finalize`` היה מסיים אותו
    בשורה שלפני הציטוט — כלומר סעיף שנקטע באמצע.
    """
    doc = md_parser.parse_document(_CONTAINERS)
    first, second = doc.sections
    assert first.end_line == second.heading_line - 1
    body = doc_sections.section_text(doc, first, True)
    assert "בתוך ציטוט" in body, "גוף הסעיף חייב להכיל את הציטוט שיושב בתוכו"


# ════════════════════════════════════════════════════════════════════
# BOM — מוסר בכניסה, ורק הוא
# ════════════════════════════════════════════════════════════════════

_BOM = "\ufeff"


def test_a_leading_bom_does_not_hide_the_headings():
    """קובץ עם BOM נותן **אותה** מפה כמו בלעדיו.

    בלי ההסרה ``markdown-it`` רואה פסקה שמתחילה בתו בלתי נראה ולא
    כותרת, והפארסר החזיר **אפס סעיפים בלי חריגה** — מפה ריקה שמתחזה
    לקובץ בלי כותרות. נמדד. הייצור לא נפגע (המראה מפענחת ב-``utf-8-sig``),
    ולכן זה נתפס רק בסקירה, על הסקריפט.
    """
    plain = "# Title\n\ntext\n\n## Sub\n"
    with_bom = md_parser.parse_document(_BOM + plain)
    without = md_parser.parse_document(plain)
    assert [(s.level, s.heading_line, s.title) for s in with_bom.sections] == \
        [(s.level, s.heading_line, s.title) for s in without.sections]
    assert len(with_bom.sections) == 2
    # **ה-BOM יורד ממה שהפרסר רואה, ולא משורות המקור.** עד PR ג של "קריאה לפי
    # סעיף" הוא ירד גם מ-``lines[0]``, ואז טקסט הסעיף הראשון לא היה זהה למה
    # ש-``lines=`` מחזיר על אותו קובץ — ראו
    # ``test_a_section_is_the_exact_source_text_even_in_crlf_and_after_a_bom``.
    assert with_bom.lines == (_BOM + plain).split("\n")
    assert with_bom.lines[1:] == without.lines[1:]


def test_only_one_bom_and_only_at_the_start_is_removed():
    """‏``U+FEFF`` באמצע הטקסט הוא ZWNBSP — תוכן, ולא נוגעים בו.

    ושני BOM רצופים: רק הראשון הוא סימון קידוד. השני הוא כבר תו בגוף
    השורה — וזה מה ש-cmark עושה בפועל, נמדד.
    """
    source = _BOM + _BOM + "# A\n\ntext " + _BOM + "here\n"
    doc = md_parser.parse_document(source)
    # מה ש**הפרסר** ראה הוא מה שהטסט הזה שואל עליו: אילו שני ה-BOM היו יורדים,
    # ``# A`` היה כותרת. היא אינה — כלומר השני נשאר, והוא תו בגוף השורה.
    assert doc.sections == [], "BOM שני בראש השורה מונע כותרת — כמו ב-cmark"
    # ושורות המקור נשארות המקור, כולל שני ה-BOM (ראו את הטסט הקודם).
    assert doc.lines == source.split("\n")
    assert _BOM in doc.lines[2]


# ════════════════════════════════════════════════════════════════════
# הכרעה 2 — ``\r`` בודד נדחה, CRLF לא
# ════════════════════════════════════════════════════════════════════

_LF = "# A\n\n## B\n\n### C\n"


def test_a_lone_cr_is_refused():
    with pytest.raises(doc_sections.InconsistentLineEndings):
        md_parser.parse_document("# A\r\r## B\r\r### C\r")


@pytest.mark.parametrize(
    "name, text, expected_line",
    [
        ("בשורה הראשונה", "# a\rb\n## c\n", 1),
        ("באמצע הקובץ", "# a\n\n## b\rx\n\n### c\n", 3),
        ("בסוף הקובץ", "# a\n\n## b\r", 3),
    ],
)
def test_the_refusal_says_where_the_lone_cr_is(name, text, expected_line):
    """מבין שלושת ערוצי הסירוב, זה היה היחיד שלא אמר איפה.

    ‏``TooManySections`` נושאת את השורה שבה נעצרנו, ו-``TypeError``
    נושא את הסוג שהתקבל. ``InconsistentLineEndings`` הורמה ריקה, ומי
    שהיה צריך לתקן את הקובץ קיבל רק "יש ``\\r`` איפשהו". המיקום ממילא
    מחושב — ``search`` מחזיר אובייקט התאמה — והוא נזרק לפח.
    """
    with pytest.raises(doc_sections.InconsistentLineEndings) as caught:
        md_parser.parse_document(text)

    assert caught.value.args == (expected_line,), name


def test_the_same_file_in_crlf_returns_the_same_line_numbers():
    """CRLF אינו מושפע — זה המקרה הנפוץ, והוא חייב להמשיך לעבוד.

    **המפה זהה, והשורות הן של המקור.** עד PR ג של "קריאה לפי סעיף" הטסט הזה
    דרש גם ``lf.lines == crlf.lines`` — כלומר ש-``lines`` יהיו מנורמלות — וזה
    הפך את טקסט הסעיף בקובץ CRLF לשונה ממה ש-``lines=`` מחזיר. מה שנשאר זהה
    הוא מה שאמור להישאר: הכותרות, הרמות ומספרי השורות.
    """
    crlf_text = _LF.replace("\n", "\r\n")
    lf = md_parser.parse_document(_LF)
    crlf = md_parser.parse_document(crlf_text)
    assert [(s.level, s.heading_line, s.end_line, s.title) for s in lf.sections] == [
        (s.level, s.heading_line, s.end_line, s.title) for s in crlf.sections
    ]
    assert crlf.lines == crlf_text.split("\n")
    assert [line.removesuffix("\r") for line in crlf.lines] == lf.lines


def test_a_section_is_the_exact_source_text_even_in_crlf_and_after_a_bom():
    """טקסט הסעיף הוא **בדיוק** מה ש-``lines=`` מחזיר על אותו טווח — גם ב-CRLF, וגם עם BOM.

    **למה זה חוזה ולא נוחות.** ``codekeeper_get_file`` מחזיר סעיף מקובץ שמור,
    והקורא הבא שלו הוא לא פעם ``codekeeper_edit_file``, שדורש ש-``old_string``
    יתאים לתוכן השמור **במדויק**. טקסט שה-``\\r`` שלו נמחק היה נכשל שם על כל
    קטע של יותר משורה אחת, בלי שום סימן שהבעיה בקריאה ולא בעריכה. ו-``lines=``
    כבר מחזיר את הבתים כפי שהם (:ref:`mcp-line-range`), כך ששתי קריאות של אותו
    טווח היו מחזירות שני טקסטים שונים.

    **והאורקל כאן אינו המימוש.** הציפייה נגזרת מ-``apply_line_range`` — הפונקציה
    שמאחורי ``lines=`` — ולא מ-``section_text``, כך שהטסט משווה בין שני מסלולי
    קוד ולא בין מסלול לעצמו.

    מוטציה שמפילה: לבנות את ``lines`` ב-``parse_document`` מ-``normalized`` (כמו
    שהיה עד PR ג) — אז ה-``\\r`` וה-BOM נעלמים מטקסט הסעיף, וההשוואה נופלת.
    """
    from mcp_server.handlers import apply_line_range

    source = "﻿# כותרת\r\nפתיחה\r\n\r\n## תת\r\nגוף\r\n"
    doc = md_parser.parse_document(source)

    assert [s.title for s in doc.sections] == ["כותרת", "תת"]
    for sec in doc.sections:
        start, end = doc_sections.section_bounds(doc, sec, True)
        expected = apply_line_range(source, start, end)["text"]
        assert doc_sections.section_text(doc, sec, True) == expected, sec.title
        # ו-``approx_bytes`` הוא הגודל האמיתי של אותו קטע, לא של גרסה מנורמלת.
        toc_row = next(r for r in doc_sections.build_toc(doc) if r["title"] == sec.title)
        assert toc_row["approx_bytes"] == len(expected.encode("utf-8"))
    # הבדיקה שאינה תלויה באף מימוש: התווים שהנרמול היה מוחק עדיין שם.
    first = doc_sections.section_text(doc, doc.sections[0], True)
    assert first.startswith("﻿# כותרת\r")


def test_counting_lines_is_not_enough_to_catch_the_lone_cr():
    """**המקרה החד, וזו הסיבה שהבדיקה היא על נוכחות ולא על ספירה.**

    בקלט הזה ``split("\\n")`` ו-``splitlines()`` נותנים **אותו מספר
    בדיוק** — שש שורות — ובכל זאת ``markdown-it-py`` מדווח על הכותרת
    האחרונה בשורה 6, בזמן שב-``split("\\n")`` היא בשורה 5. שומר שהיה
    משווה ספירות היה עובר את הקלט הזה ומחזיר מפה שמצביעה לשורה הלא
    נכונה, עם ``ok: true``.
    """
    sneaky = "# A\n\n## B\rX\n\n### C\n"
    assert len(sneaky.split("\n")) == len(sneaky.splitlines()) == 6, "הנחת המקרה"

    plain = MarkdownIt("commonmark").disable("inline")
    tokens = plain.parse(sneaky, {})
    by_markdown_it = [t.map[0] + 1 for t in tokens if t.type == "heading_open"]
    by_split = [i + 1 for i, ln in enumerate(sneaky.split("\n")) if ln.startswith("#")]
    assert by_markdown_it[-1] == 6 and by_split[-1] == 5, "שתי הספירות נפרדות כאן"

    with pytest.raises(doc_sections.InconsistentLineEndings):
        md_parser.parse_document(sneaky)


# ════════════════════════════════════════════════════════════════════
# הכרעה 3 — front matter אינו מזיז שורות ואינו מייצר סעיף מומצא
# ════════════════════════════════════════════════════════════════════

_FRONT_MATTER = """---
summary: מסמך לדוגמה
tags: [a, b]
---

# כותרת אמיתית

## סעיף
"""


def test_front_matter_does_not_become_a_section():
    """בלי הטיפול, שתי שורות ה-YAML היו כותרת setext ברמה 2 בשורה 2.

    נמדד: פארסר בלי התוסף מחזיר על הקלט הזה
    ``[('h2', 2, 'summary: …\\ntags: [a, b]'), ('h1', 6, …), ('h2', 8, …)]``.
    """
    doc = md_parser.parse_document(_FRONT_MATTER)
    assert [(s.level, s.heading_line, s.title) for s in doc.sections] == [
        (1, 6, "כותרת אמיתית"),
        (2, 8, "סעיף"),
    ]


def test_the_document_lines_are_the_source_and_not_the_parsed_text():
    """**הטענה המרכזית של ההכרעה הזאת.**

    ``Document.lines`` הן שורות המקור. קורא שיבקש סעיף שמכיל את הבלוק
    חייב לקבל את ה-YAML עצמו — לא שורות ריקות, ולא טקסט שעבר עיבוד.
    ומכיוון שמספרי השורות **זהים** בשני המצבים, טעות כאן אינה מסגירה
    את עצמה באף מספר.
    """
    doc = md_parser.parse_document(_FRONT_MATTER)
    assert doc.lines == _FRONT_MATTER.split("\n")
    assert doc.lines[1] == "summary: מסמך לדוגמה"

    # וקצה-לקצה: הטקסט שהקורא באמת מקבל
    whole = doc_sections.section_text(doc, doc.sections[0], True)
    assert whole.startswith("# כותרת אמיתית")


def test_an_unclosed_front_matter_block_is_a_no_op():
    """בלי סוגר אין front matter, וה-``---`` חוזר להיות קו רגיל."""
    doc = md_parser.parse_document("---\na: 1\n\n# כותרת\n")
    assert [(s.level, s.heading_line, s.title) for s in doc.sections] == [(1, 4, "כותרת")]


@pytest.mark.parametrize(
    "name, block",
    [
        ("בלי בלוק", ""),
        ("רגיל", "---\na: 1\n---\n"),
        ("סוגר ...", "---\na: 1\n...\n"),
        ("פותח מוזח", "  ---\na: 1\n---\n"),
        ("פותח רווח בסוף", "--- \na: 1\n---\n"),
        ("סוגר מוזח", "---\na: 1\n  ---\n"),
        ("סוגר רווח בסוף", "---\na: 1\n--- \n"),
        ("ארבעה מקפים", "----\na: 1\n----\n"),
        ("לא נסגר", "---\na: 1\n"),
        ("פותח עם טקסט", "---title\na: 1\n---\n"),
    ],
)
def test_front_matter_never_moves_a_line_number(name, block):
    """עשר צורות, וביניהן ארבע שנמדדו כחלוקות בין שני כללים שנכתבו ביד.

    הטענה היא לא "הבלוק זוהה" אלא **שהכותרות יושבות בשורות שבהן הן
    באמת יושבות בקובץ**. זה מה שמחזיק את ההבטחה שכל שורה שהמפה מחזירה
    אפשר לבקש עם ``lines=``, והוא נכון כאן בזכות זה שהטקסט אינו משתנה
    כלל — לא נמחק ולא הוחלף.
    """
    text = block + "# כותרת אמיתית\n\ntext\n\n## סעיף\n"
    lines = text.split("\n")
    doc = md_parser.parse_document(text)
    found = {s.title: s.heading_line for s in doc.sections}
    assert found["כותרת אמיתית"] == lines.index("# כותרת אמיתית") + 1
    assert found["סעיף"] == lines.index("## סעיף") + 1
    assert doc.lines == lines


# ════════════════════════════════════════════════════════════════════
# הכרעה 4 — התקרה נאכפת בתוך הפרסור
# ════════════════════════════════════════════════════════════════════

def _many_headings(count):
    return "".join(f"## h{i}\n\nbody {i}\n\n" for i in range(count))


def test_the_ceiling_stops_inside_the_parse_and_not_after_it():
    """הראיה היא **היכן** נעצרנו, ולא רק שהחריגה הורמה.

    ``TooManySections`` נושאת את מספר השורה שבה הכלל עצר. אם הבדיקה
    הייתה רצה אחרי ``md.parse``, כל העבודה כבר הייתה נעשית — והמספר
    היה סוף הקובץ או לא היה קיים כלל.
    """
    text = _many_headings(50)
    total_lines = len(text.split("\n"))
    assert total_lines == 201, "הנחת המקרה"
    with pytest.raises(doc_sections.TooManySections) as caught:
        md_parser.parse_document(text, max_sections=5)
    stopped_at = caught.value.args[0]

    # הכותרת השישית — זו שחוצה תקרה של חמש — יושבת בשורה 21, והכלל נורה
    # בתחילת הבלוק שאחריה. הסף כאן הדוק בכוונה: ``< total_lines`` לבדו
    # היה עובר גם על מימוש שמפרסר הכול ומסנן בסוף, וזה בדיוק מה שנמדד
    # בבדיקת מוטציה שקרה לניסוח הרופף הקודם.
    assert 0 < stopped_at < 40, (stopped_at, total_lines)


def test_the_second_gate_catches_a_section_that_the_in_parse_rule_never_sees():
    """**השער השני אינו קוד מת, וזה נמדד.**

    הכלל שבתוך הפרסור נקרא ב**תחילת** בלוק, ולכן הסעיף האחרון בקובץ —
    זה שאין אחריו בלוק נוסף — אינו נסרק על ידו לעולם. בקלט הזה שש
    הכותרות נגמרות בסוף הקובץ ממש, והסירוב מגיע מהשער שאחרי הפרסור.
    הארגומנט הוא סוף הקובץ, וזה מה שמבדיל בין שני השערים.
    """
    text = "".join(f"## h{i}\n\n" for i in range(6))
    total_lines = len(text.split("\n"))
    with pytest.raises(doc_sections.TooManySections) as caught:
        md_parser.parse_document(text, max_sections=5)
    assert caught.value.args[0] == total_lines


def test_a_file_with_exactly_the_ceiling_passes():
    """הגבול זהה ל-``Capped.append`` ול-``add_section``: הסעיף שמעליו עוצר."""
    doc = md_parser.parse_document(_many_headings(5), max_sections=5)
    assert len(doc.sections) == 5
    with pytest.raises(doc_sections.TooManySections):
        md_parser.parse_document(_many_headings(6), max_sections=5)


def test_the_default_ceiling_is_the_documented_constant():
    """טענת O(1) על הערך, במקום לבנות 50,001 סעיפים אמיתיים בכל ריצת CI."""
    import inspect

    assert md_parser.MAX_SECTIONS == 50_000
    assert md_parser.MAX_SECTIONS is doc_sections.MAX_SECTIONS, "ייצוא-מחדש, לא עותק"
    default = inspect.signature(md_parser.parse_document).parameters["max_sections"].default
    assert default is md_parser.MAX_SECTIONS, "ברירת המחדל היא התקרה, לא None"


def test_the_ceiling_can_be_turned_off_explicitly():
    doc = md_parser.parse_document(_many_headings(20), max_sections=None)
    assert len(doc.sections) == 20


def test_the_counter_never_examines_a_token_twice():
    """המונה סורק רק טוקנים חדשים — אחרת הוא O(n²) והתקרה היא המחיר.

    טענה מדידה על המונה עצמו, ולא בדיקת זמן שמתנדנדת ב-CI.
    """
    counter = md_parser._SectionCounter(max_sections=10)
    tokens = []
    for step in range(20):
        tokens.extend([_FakeToken("paragraph_open", 0), _FakeToken("heading_open", 0)])
        counter.scan(tokens)
        assert counter.examined <= len(tokens), f"סריקה חוזרת בצעד {step}"
    assert counter.examined == len(tokens)
    assert counter.seen == 20


class _FakeToken:
    """טוקן מינימלי למונה.

    ‏``type`` הוא מה שהמונה קורא היום; ``level`` נשאר כאן כי הוא מה
    שמבדיל כותרת שנכנסת למפה מכותרת שבתוך מכל, וזו בדיוק ההבחנה שהמונה
    **אינו** עושה יותר — טסט שבונה טוקן בלי ``level`` לא היה יכול
    להראות את זה.
    """

    def __init__(self, type_, level):
        self.type = type_
        self.level = level


def test_the_counter_counts_headings_inside_containers():
    """התקרה מגבילה עבודה ולא תוצאה, ולכן כותרת במכל נספרת.

    היא **אינה** נכנסת למפה — זה נבדק ב-
    ``test_a_heading_inside_a_container_is_not_a_section`` — אבל היא
    עולה בדיוק כמו כל כותרת אחרת. נמדד: 500KB של ``> ## h`` הם ~64,000
    כותרות, וספירה לפי ``level == 0`` ראתה בהן אפס ולא עצרה לעולם.
    """
    counter = md_parser._SectionCounter(max_sections=100)
    counter.scan([_FakeToken("heading_open", 1), _FakeToken("heading_open", 2)])
    assert counter.seen == 2


def test_the_ceiling_is_not_fooled_by_a_container_heading_in_the_last_block():
    """הדלף שהיה נפתח אילו רק המונה היה משתנה, בלי השער השני.

    הכלל שבתוך הפרסור נקרא בתחילת כל בלוק ולכן אינו רואה את הבלוק
    האחרון, והשער שאחרי הפרסור היה סופר **סעיפים** — שכאן הם אפס, כי
    כל הכותרות בתוך ציטוט. כלומר שני השערים היו מודדים שני דברים
    שונים, והקלט הזה היה עובר בלי שום סירוב. נמדד בדיוק כך.
    """
    ceiling = 20
    text = "> ## q\n\n" * ceiling + "> ## last\n"

    with pytest.raises(md_parser.TooManySections):
        md_parser.parse_document(text, max_sections=ceiling)


# ════════════════════════════════════════════════════════════════════
# תקרת השורות ותקרת הטוקנים (#3391)
# ════════════════════════════════════════════════════════════════════

def _table(rows, columns=2):
    """טבלה אחת — כלומר קריאה אחת לכלל ``table`` של markdown-it, שבונה את כולה."""
    head = "|" + "|".join(f" h{c} " for c in range(columns)) + "|\n"
    rule = "|" + "|".join("---" for _ in range(columns)) + "|\n"
    body = "".join(
        "|" + "|".join(f" {r}.{c} " for c in range(columns)) + "|\n" for r in range(rows)
    )
    return head + rule + body


def _refusal_line(tokens, limit):
    """השורה שסירוב בתקרה ``limit`` אמור לשאת, מתוך זרם הטוקנים **בלי** תקרה.

    הפרסור דטרמיניסטי, ולכן ``limit`` הטוקנים הראשונים של פרסור עם תקרה הם
    בדיוק ``limit`` הטוקנים הראשונים של פרסור בלעדיה — והשורה היא של האחרון
    מביניהם שיש לו ``map``. זו ההגדרה שהסירוב מבטיח, מנוסחת מהצד של הפלט ולא
    של המימוש: ``test_the_refusal_line_is_where_the_parse_was_for_every_limit``
    משווה בין השניים על כל תקרה אפשרית.
    """
    for token in reversed(tokens[:limit]):
        if token.map is not None:
            return token.map[0] + 1
    return None


def _count_appends(monkeypatch):
    """כמה פעמים נקרא ``_CappedTokens.append`` — כולל הקריאה שסירבה."""
    calls = []
    real = md_parser._CappedTokens.append

    def counting(self, token):
        calls.append(token.type)
        return real(self, token)

    monkeypatch.setattr(md_parser._CappedTokens, "append", counting)
    return calls


def test_the_token_ceiling_stops_in_the_middle_of_a_table(monkeypatch):
    """טבלה נבנית כולה בקריאה אחת לכלל, ובכל זאת הפרסור נעצר באמצעה.

    **שתי ראיות, ולכל אחת מוטציה שמפילה אותה.** מספר הקריאות ל-``append``
    הוא ``limit + 1`` בדיוק — ``limit`` שנכנסו, ואחת שסירבה — ולא מספר הטוקנים
    של הטבלה כולה; והשורה שהסירוב נושא יושבת בתחילת הטבלה ולא בשורה האחרונה
    שלה. בדיקה שהייתה רצה אחרי ``md.parse``, או בתחילת בלוק כמו תקרת הכותרות,
    הייתה רואה את הטבלה רק אחרי שכל הטוקנים שלה כבר נוצרו — ושתי הראיות היו
    נופלות.
    """
    text = _table(rows=200)
    full = md_parser._MD.parse(text)
    limit = 100
    expected_line = _refusal_line(full, limit)
    last_row = text.count("\n")
    assert 3 <= expected_line < last_row // 4, "הנחת המקרה: העצירה ברבע הראשון של הטבלה"
    assert len(full) > 10 * limit, "הנחת המקרה: הטבלה ארוכה בהרבה מהתקרה"

    calls = _count_appends(monkeypatch)
    with pytest.raises(doc_sections.TooManyTokens) as caught:
        md_parser.parse_document(text, max_tokens=limit)

    assert len(calls) == limit + 1, "הבדיקה אינה רצה בכל טוקן שנוצר"
    assert caught.value.line == expected_line
    assert caught.value.limit == limit
    assert caught.value.args == (expected_line, limit)


def test_the_token_ceiling_stops_in_the_middle_of_a_list(monkeypatch):
    """אותה ראיה ברשימה — מבנה שנבנה גם הוא בקריאה אחת לכלל ``list``."""
    text = "".join(f"- item {i}\n" for i in range(300))
    full = md_parser._MD.parse(text)
    limit = 100
    expected_line = _refusal_line(full, limit)
    assert expected_line < 300 // 4, "הנחת המקרה: העצירה ברבע הראשון של הרשימה"

    calls = _count_appends(monkeypatch)
    with pytest.raises(doc_sections.TooManyTokens) as caught:
        md_parser.parse_document(text, max_tokens=limit)

    assert len(calls) == limit + 1
    assert (caught.value.line, caught.value.limit) == (expected_line, limit)


def test_the_refusal_line_is_where_the_parse_was_for_every_limit():
    """על כל תקרה אפשרית, מ-0 ועד מעבר לסוף: הסירוב זהה להגדרה שמנוסחת מהפלט.

    המסמך עובר בכל ענף שמייצר טוקנים — front matter, כותרות משני הסוגים,
    ציטוט ורשימה מקוננים, טבלה עם שורה קצרה, גדר, HTML, קוד מוזח, קו והגדרת
    קישור — כי ``_last_line`` נשען על כך שכל כלל מציב את ``map`` מיד אחרי
    ``push``, **לפני** הטוקן הבא. כלל שיציב אותו מאוחר יותר ישבור את
    ההשוואה כאן, ולא ישבור אותה בשקט אצל הלקוח.
    """
    text = (
        "---\na: 1\n---\n\n# כותרת\n\nפסקה\nהמשך\n\n> ## בציטוט\n> טקסט\n\n"
        "- פריט\n  - מקונן\n- ## בפריט\n\n| a | b |\n|---|---|\n| 1 | 2 |\n| 3 |\n\n"
        "```py\nx = 1\n```\n\nסטקסט\n------\n\n<div>\nhtml\n</div>\n\n    code\n\n***\n"
        "[ref]: /url\n"
    )
    full = md_parser._MD.parse(text)
    for limit in range(len(full) + 2):
        if limit >= len(full):
            md_parser.parse_document(text, max_tokens=limit)
            continue
        with pytest.raises(doc_sections.TooManyTokens) as caught:
            md_parser.parse_document(text, max_tokens=limit)
        assert caught.value.line == _refusal_line(full, limit), limit


def test_a_file_with_exactly_the_token_ceiling_passes():
    """אותה צורת גבול כמו תקרת הכותרות: ``limit`` טוקנים עוברים, ``limit + 1`` לא."""
    text = _table(rows=5) + "\n# כותרת\n\n- פריט\n"
    count = md_parser.token_count(text)

    doc = md_parser.parse_document(text, max_tokens=count)
    assert [s.title for s in doc.sections] == ["כותרת"]
    with pytest.raises(doc_sections.TooManyTokens):
        md_parser.parse_document(text, max_tokens=count - 1)


def test_a_refusal_before_any_token_with_a_place_carries_no_line():
    """``max_tokens=0``: הטוקן הראשון כבר חורג, ואין עדיין טוקן שיש לו ``map``.

    ``None`` ולא 0 או 1 — מספר שורה שהיה נראה אמיתי היה מצביע על מקום שהפרסור
    מעולם לא הגיע אליו. המטפל ממיר את ``None`` להיעדר השדה ``line``.
    """
    with pytest.raises(doc_sections.TooManyTokens) as caught:
        md_parser.parse_document("# a\n", max_tokens=0)
    assert caught.value.line is None
    assert caught.value.args == (None, 0)


def test_a_refusal_deep_inside_nested_containers_reaches_the_caller():
    """K11: החריגה עוברת דרך שלוש קריאות מקוננות של הספרייה ויוצאת כסירוב.

    טבלה בתוך פריט רשימה בתוך ציטוט — כל רמה היא ``tokenize`` מקונן, וה-``try``
    היחידים במסלול הם ``except IndexError`` צרים (נקרא במקור של 4.2.0). אילו
    רמה כלשהי הייתה בולעת חריגות, הפרסור היה ממשיך ומחזיר ``Document`` חלקי —
    ובדיוק זה מה שהטסט שולל: אין ערך החזרה, יש חריגה, והשורה שלה בתוך הטבלה.
    """
    text = "# לפני\n\n> - | a | b |\n>   |---|---|\n" + "".join(
        f">   | {i} | x |\n" for i in range(30)
    )
    full = md_parser._MD.parse(text)
    assert "table_open" in [t.type for t in full], "הנחת המקרה: זו טבלה"
    limit = 60

    with pytest.raises(doc_sections.TooManyTokens) as caught:
        md_parser.parse_document(text, max_tokens=limit)
    assert caught.value.line == _refusal_line(full, limit)
    assert 5 < caught.value.line < text.count("\n"), "העצירה בתוך הטבלה המקוננת"


def test_the_line_ceiling_refuses_before_the_parse_starts(monkeypatch):
    """הראיה: ``_MD.parse`` אינו נקרא בכלל, והחריגה נושאת את הספירה ואת התקרה.

    מה שהתקרה קיימת כדי לחסום — המערכים ש-``StateBlock`` בונה לכל שורה,
    ורשימות הציטוט לכל שורה בכל רמה — נבנה בתוך ``_MD.parse``. בדיקה שהייתה
    רצה אחריו, למשל על ``len(lines)``, הייתה מסרבת רק אחרי שכל העלות כבר שולמה.
    """
    parses = []
    real = md_parser._MD.parse

    def spy(*args, **kwargs):
        parses.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(md_parser._MD, "parse", spy)
    with pytest.raises(doc_sections.TooManyLines) as caught:
        md_parser.parse_document("a\n" * 10, max_lines=10)

    assert parses == [], "הפרסור התחיל לפני שתקרת השורות נבדקה"
    assert (caught.value.total_lines, caught.value.limit) == (11, 10)
    assert caught.value.args == (11, 10)


@pytest.mark.parametrize(
    "text",
    ["", "a", "a\n", "\n", "\n\n", "a\nb", "a\r\nb\r\n", "﻿a\nb", "﻿", "# a\n\n## b\n\n"],
)
def test_the_line_ceiling_counts_exactly_like_count_lines(text):
    """R6: הספירה היא הנוסחה של ``count_lines`` — עותק שני בכוונה, ולכן מושווית כאן.

    ``services`` אינו מייבא מ-``mcp_server``, וטסט רשאי לייבא משניהם. המספר
    ש-``too_many_lines`` מחזיר הוא אותו מספר שהלקוח רואה בכל שדה ``lines``,
    ולכן ``lines=[start, end]`` הוא הדרך לקרוא קובץ שסורב. ההשוואה היא על הטקסט
    שאחרי שער הכניסה, כי שם הפרסר סופר: BOM אחד מוסר, והוא אינו מעבר שורה —
    ולכן ההבדל היחיד מ-``count_lines`` על הטקסט הגולמי הוא קובץ שכולו BOM.

    הגבול נבדק משני הצדדים: ``count`` עובר, ``count - 1`` מסרב עם ``count``.
    """
    from mcp_server.handlers import count_lines

    count = count_lines(md_parser._entry_checks(text))
    md_parser.parse_document(text, max_lines=count)
    with pytest.raises(doc_sections.TooManyLines) as caught:
        md_parser.parse_document(text, max_lines=count - 1)
    assert caught.value.total_lines == count


def test_the_default_line_ceiling_is_exact_at_its_own_number():
    """ברירת המחדל עצמה, ולא תקרה מוקטנת: ``MAX_LINES`` שורות עוברות, אחת נוספת לא.

    זול — 8,000 שורות קצרות הן עשרות מילישניות — ולכן נבדק על הקבוע האמיתי.
    """
    at_ceiling = "a\n" * (md_parser.MAX_LINES - 1) + "a"
    assert at_ceiling.count("\n") + 1 == md_parser.MAX_LINES
    md_parser.parse_document(at_ceiling)
    with pytest.raises(doc_sections.TooManyLines) as caught:
        md_parser.parse_document(at_ceiling + "\n")
    assert (caught.value.total_lines, caught.value.limit) == (
        md_parser.MAX_LINES + 1, md_parser.MAX_LINES)


def test_the_new_defaults_are_the_documented_constants():
    """ברירות המחדל בחתימה **הן** הקבועים — לא ``None``, ולא עותק של המספר."""
    import inspect

    params = inspect.signature(md_parser.parse_document).parameters
    assert params["max_lines"].default is md_parser.MAX_LINES
    assert params["max_tokens"].default is md_parser.MAX_TOKENS


# שני הטסטים הבאים מפרסרים קלט שעובר את שתי התקרות, ולכן הם במסלול ``md-heavy`` של
# ``unit-tests`` ב-``.github/workflows/ci.yml``. שאר הקובץ נשאר במסלול הרגיל.
@pytest.mark.md_heavy
def test_the_two_ceilings_can_be_turned_off_explicitly():
    """``None`` מכבה כל אחת מהן — על קלט שעובר את שתי ברירות המחדל."""
    text = "- a\n" * 10_000
    assert text.count("\n") + 1 > md_parser.MAX_LINES
    assert md_parser.token_count(text) > md_parser.MAX_TOKENS

    with pytest.raises(doc_sections.TooManyLines):
        md_parser.parse_document(text)
    with pytest.raises(doc_sections.TooManyTokens):
        md_parser.parse_document(text, max_lines=None)
    doc = md_parser.parse_document(text, max_lines=None, max_tokens=None)
    assert len(doc.lines) == 10_001


@pytest.mark.md_heavy
def test_the_measuring_entries_count_past_the_ceilings():
    """``token_count`` ו-``front_matter_end`` רצים בלי תקרות, בכוונה.

    המדד צריך לומר כמה רחוק קובץ נמצא מ-``MAX_TOKENS`` — גם כשהוא מעליה — והשניים
    רצים רק בסקריפטים, על קבצי הריפו. תקרה כאן הייתה הופכת את המדידה לסירוב.
    """
    body = "- a\n" * 10_000
    assert md_parser.token_count(body) == 50_002
    page = "---\nsummary: x\n---\n\n" + body
    assert md_parser.front_matter_end(page) == 3


def test_max_sections_cannot_be_reached_by_markdown_under_the_default_ceilings():
    """הטענה בדוקסטרינג של המודול, כחשבון ולא כמשאלה.

    כל כותרת פותחת בשורה משלה — שתי כותרות אינן מתחילות באותה שורה (נבדק
    ב-fuzz של 30,000 מסמכים) — ולכן קובץ שעובר את תקרת השורות מחזיק לכל היותר
    ``MAX_LINES`` כותרות. וגם מצד הטוקנים: כותרת היא שלושה טוקנים, כך ש-
    ``MAX_SECTIONS + 1`` כותרות דורשות יותר מ-``MAX_TOKENS``. כל אחד מהשניים
    לבדו מספיק. והקלט שפעם הוכיח את תקרת הכותרות — ``MAX_SECTIONS + 1``
    כותרות — מסורב היום בתקרת השורות, לפני הפרסור.
    """
    assert md_parser.MAX_LINES < md_parser.MAX_SECTIONS
    assert md_parser.token_count("# h\n") == 3
    assert md_parser.MAX_TOKENS < 3 * (md_parser.MAX_SECTIONS + 1)

    with pytest.raises(doc_sections.TooManyLines):
        md_parser.parse_document("# h\n" * (md_parser.MAX_SECTIONS + 1))


def test_two_threads_with_different_ceilings_never_see_each_others_list():
    """U1: הרשימה עם התקרה חיה ב-``env`` של הפרסור, לא על ``_MD`` המשותף.

    שלושה חוטים מפרסרים את אותו טקסט יחד — שניים עם תקרות שונות ואחד בלי —
    עם ``setswitchinterval(1e-6)`` כדי שהמתזמן יחליף חוט בין כל כמה פקודות.
    כל חוט חייב לקבל את התוצאה שלו בדיוק: הסירוב עם **התקרה שלו** והשורה
    שלה, או מעבר מלא. מצב שהיה יושב על המופע המשותף היה מערבב ביניהם, ונמדד
    בריצת בקרה שזה בדיוק מה שהטסט הזה תופס (ראו את גוף ה-PR).

    **וחוט שמת מפיל את הטסט.** כל חוט מחזיר את רשימת התוצאות שלו דרך ``Future``,
    ו-``result()`` מעלה בחוט הראשי כל חריגה שלא נתפסה — כולל חריגה שנזרקת בתוך
    ``except`` עצמו. הגרסה הראשונה אספה חריגות לרשימה משותפת בתוך ה-``except``,
    ובהרצה על main (T2) עברה: שם ``doc_sections.TooManyTokens`` אינו קיים, ה-``except``
    זרק ``AttributeError``, החוטים מתו בשקט, והרשימה נשארה ריקה.
    """
    import threading
    from concurrent.futures import ThreadPoolExecutor

    text = _table(rows=40)
    full = md_parser._MD.parse(text)
    limits = (20, 60, None)
    expected = {limit: _refusal_line(full, limit) for limit in limits if limit is not None}
    assert len(set(expected.values())) == len(expected), "הנחת המקרה: שורות שונות"
    rounds = 150
    barrier = threading.Barrier(len(limits))

    def worker(limit):
        barrier.wait()
        outcomes = []
        for _ in range(rounds):
            try:
                md_parser.parse_document(text, max_tokens=limit)
            except doc_sections.TooManyTokens as exc:
                outcomes.append((exc.limit, exc.line))
            else:
                outcomes.append("passed")
        return outcomes

    previous = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        with ThreadPoolExecutor(max_workers=len(limits)) as pool:
            futures = {limit: pool.submit(worker, limit) for limit in limits}
            results = {limit: future.result() for limit, future in futures.items()}
    finally:
        sys.setswitchinterval(previous)

    for limit, outcomes in results.items():
        want = "passed" if limit is None else (limit, expected[limit])
        assert outcomes == [want] * rounds, (limit, sorted(set(map(repr, outcomes))))


# ---- המלכודת של ``StateCore``: ``tokens or []`` ----


def test_a_capped_list_passed_to_the_statecore_constructor_is_silently_replaced():
    """העובדה שבגללה הרשימה מותקנת בכלל core ולא בבנאי — מקובעת, כדי שנדע אם תשתנה.

    ``StateCore.__init__`` עושה ``self.tokens = tokens or []``, ורשימה חדשה תמיד
    ריקה — כלומר falsy. רשימה עם תקרה שהייתה מועברת כאן הייתה מוחלפת ב-``[]``
    רגיל בלי שום אות, והפרסור היה רץ בלי תקרה ונראה בדיוק כמו פרסור איתה.
    """
    from markdown_it.rules_core import StateCore

    capped = md_parser._CappedTokens(3)
    state = StateCore("# a\n", md_parser._MD, {}, capped)
    assert state.tokens is not capped
    assert type(state.tokens) is list


def test_the_ceiling_is_installed_by_a_core_rule_right_before_block_and_enforced():
    """הכוח עצמו: הכלל ``ck_max_tokens`` רץ לפני ``block``, ופרסור אמיתי נעצר בתקרה.

    זה הטסט שמפיל את המוטציה "הרשימה עוברת בבנאי של ``StateCore`` במקום
    בכלל core": בלי הכלל אין מי שיתקין את הרשימה, והפרסור נכשל ב-
    ``RuntimeError`` של המעקה — או, אם גם המעקה הוסר, עובר בלי שום תקרה. בשני
    המקרים אין כאן ``TooManyTokens``.
    """
    core = md_parser._MD.get_active_rules()["core"]
    assert "ck_max_tokens" in core
    assert core.index("ck_max_tokens") < core.index("block")

    with pytest.raises(doc_sections.TooManyTokens) as caught:
        md_parser.parse_document(_table(rows=20), max_tokens=10)
    assert caught.value.limit == 10


def _parser_with_extra_core_rule(name, rule, *, before):
    """מופע כמו ``_MD`` — אותה בנייה בדיוק — עם כלל core נוסף, בשביל טסטי המעקים."""
    md = md_parser._build_parser()
    md.core.ruler.before(before, name, rule)
    md.parse("# warm-up\n")
    return md


def test_a_swapped_token_list_fails_loudly_instead_of_parsing_without_a_ceiling(monkeypatch):
    """המעקה ב-``parse_document``: רשימה שהוחלפה אחרי ההתקנה היא ``RuntimeError``.

    כלל שמחליף את ``state.tokens`` ברשימה רגילה אחרי ``ck_max_tokens`` מדמה כל
    מסלול עתידי שבו הרשימה שלנו אינה זו שהפרסור כותב אליה — שינוי בספרייה,
    כלל נוסף, או התקנה אחרת. בלי המעקה הפרסור היה עובר את כל הטבלה, והסירוב
    שהתקרה אמורה לתת לא היה מגיע לעולם.
    """
    def swap(state):
        state.tokens = []

    swapping = _parser_with_extra_core_rule("swap", swap, before="block")
    monkeypatch.setattr(md_parser, "_MD", swapping)
    with pytest.raises(RuntimeError, match="תקרת הטוקנים לא נאכפה"):
        md_parser.parse_document(_table(rows=20), max_tokens=10)


def test_tokens_that_exist_before_the_ceiling_is_installed_fail_loudly(monkeypatch):
    """המעקה בכלל עצמו: טוקן שנוצר לפני ``ck_max_tokens`` הוא ``RuntimeError``, לא נמחק.

    בלי המעקה, ההצבה ``state.tokens = capped`` הייתה זורקת את הטוקן שכבר נוצר
    בשקט — מפה שחסר בה משהו בלי שום אות.
    """
    from markdown_it.token import Token

    def early(state):
        state.tokens.append(Token("paragraph_open", "p", 1))

    pushing_early = _parser_with_extra_core_rule("early", early, before="ck_max_tokens")
    monkeypatch.setattr(md_parser, "_MD", pushing_early)
    with pytest.raises(RuntimeError, match="לפני הכלל ck_max_tokens"):
        md_parser.parse_document("# a\n", max_tokens=10)


# ════════════════════════════════════════════════════════════════════
# המופע המשותף — נבנה **במלואו** לפני שהוא מתפרסם
# ════════════════════════════════════════════════════════════════════

def test_every_ruler_a_real_parse_uses_is_compiled_before_publish(monkeypatch):
    """אף ruler לא נבנה בפעם הראשונה **תוך כדי** פרסור.

    ‏``markdown-it`` בונה את רשימת הכללים של כל ruler עצלה, בקריאה
    הראשונה ל-``getRules``, בלי מנעול; ו-``Ruler.__compile__`` מפרסם
    מילון ריק לפני שהוא ממלא אותו. כלומר שני חוטים שמפרסרים ראשונים
    יחד יכולים לראות רשימת כללים חלקית — ואז ``parse_document`` מחזיר
    מפה ריקה למסמך שיש בו כותרות, בלי שום חריגה.

    ‏``_build_parser`` סוגר את זה בפרסור חימום. **הטסט הזה בודק את
    הכיסוי ולא את הקריאה**: הוא מרגל אחרי ``getRules`` ומחפש ruler
    שהגיע אליו לא מקומפל. לכן הוא לא יתיישן — אם גרסה עתידית של
    ``markdown-it`` תוסיף ruler למסלול והחימום יפספס אותו, הטסט ייפול
    במקום שהחלון ייפתח בשקט.

    **ולמה אין כאן טסט עם חוטים, למרות ש-T1 ב-``TESTING-PATTERNS``
    דורש שתכונת מקביליות תיבדק במקביל.** מה שהקוד מבטיח הוא תכונה
    **דטרמיניסטית** — "כל ruler שפרסור אמיתי צורך מקומפל לפני
    הפרסום" — וזה בדיוק מה שנטען כאן. הסירוב המקבילי עצמו נמדד
    בהרצת עומס ולא בטסט: טסט חוטים היה מנסה להוכיח **היעדר** מרוץ,
    וריצה ירוקה שלו אינה ראיה. המספרים, לפני ואחרי, בגוף ה-PR.
    """
    from markdown_it.ruler import Ruler

    md = md_parser._build_parser()
    by_id = {
        id(md.core.ruler): "core",
        id(md.block.ruler): "block",
        id(md.inline.ruler): "inline",
        id(md.inline.ruler2): "inline2",
    }
    found_uncompiled = []
    original = Ruler.getRules

    def spy(self, chainName=""):
        if self.__cache__ is None:
            found_uncompiled.append(by_id.get(id(self), f"<{id(self)}>"))
        return original(self, chainName)

    monkeypatch.setattr(Ruler, "getRules", spy)
    # מסמך מייצג ולא מינימלי: כותרת, מכל, טבלה, גדר ו-front matter —
    # כדי שכל ענף במסלול יתבקש להביא את הכללים שלו.
    md.parse(
        "---\na: 1\n---\n\n# כותרת\n\n> ## בציטוט\n\n- ## בפריט\n\n"
        "| a | b |\n|---|---|\n| 1 | 2 |\n\n```py\nx = 1\n```\n\nסטקסט\n------\n"
    )

    assert not found_uncompiled, (
        "פרסור החימום ב-``_build_parser`` פספס rulers שפרסור אמיתי צורך, "
        f"והם נבנו תוך כדי הפרסור: {sorted(set(found_uncompiled))}. "
        "זה החלון של lazy-init-guard-publish-order — הרחב את מסמך החימום."
    )


def test_token_count_is_the_tool_parsers_own_count_and_not_an_export():
    """המדד למדידה סופר על ``_MD`` — המופע שהכלי מריץ — ונשאר מחוץ לחוזה של ``__all__``.

    הסקריפט שמודד את עלות הפרסור קרא ל-``_build_parser`` הפרטית ובנה פרסר
    חדש לכל קובץ; ``token_count`` היא אותה תלות בגלוי (#3433, SUGG-010).
    """
    text = "---\na: 1\n---\n\n# כותרת\n\n> ## בציטוט\n\n- פריט\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"

    assert md_parser.token_count(text) == len(md_parser._MD.parse(text))
    assert md_parser.token_count("") == 0
    assert "token_count" not in md_parser.__all__


def test_the_ceiling_anchor_fails_loudly_when_the_plugin_is_not_registered():
    """העוגן ``before("front_matter", ...)`` קונה כשל מיידי — ועל מה בדיוק.

    ה-docstring של ``_build_parser`` טען קודם שהעוגן תופס **תלות
    חסרה**, וזה לא מדויק: חבילה שאינה מותקנת מפילה את הייבוא שבראש
    הקובץ, הרבה לפני שמגיעים לכאן. מה שהעוגן באמת תופס הוא **הסרה של
    הרישום** — מישהו שימחק את ``.use(front_matter_plugin)`` וישאיר את
    השורה הזאת. הטסט מקבע את המנגנון שהמשפט המתוקן מתאר.
    """
    bare = MarkdownIt("commonmark").disable("inline")

    with pytest.raises(KeyError, match="front_matter"):
        bare.block.ruler.before("front_matter", "ck_max_sections", md_parser._ceiling_rule)


def test_a_heading_token_without_a_map_is_refused_and_not_dropped():
    """הענף היחיד במודול שהיה מפיל סעיף בשקט — עכשיו מרים.

    אומת מול ``rules_block/heading.py`` ו-``lheading.py``: כל מסלול
    שדוחף ``heading_open`` מציב ``map`` ללא תנאי, ולכן הענף אינו ניתן
    להגעה היום והטסט בונה את המצב ביד. מה שנבדק הוא ההכרעה: מפה שחסר
    בה סעיף, בלי לוג ובלי חריגה, היא בדיוק ה"לא נמצא שנראה כמו נשבר"
    שה-docstring של המודול מצהיר שאין בו.
    """

    class _MaplessHeading:
        type = "heading_open"
        level = 0
        tag = "h2"
        markup = "##"
        map = None

    with pytest.raises(RuntimeError, match="heading_open"):
        md_parser._sections_from_tokens([_MaplessHeading()], total_lines=1)


# ════════════════════════════════════════════════════════════════════
# הכרעה 5 — ``inline`` כבוי, והשם גולמי
# ════════════════════════════════════════════════════════════════════

def test_the_inline_core_rule_is_disabled():
    """נמדד: עם הכלל כבוי, הכללים הליבתיים הפעילים הם
    ``['normalize', 'ck_max_tokens', 'block', 'text_join']`` — השני הוא שלנו
    (#3391), ומקומו לפני ``block`` נבדק ב-
    ``test_the_ceiling_is_installed_by_a_core_rule_right_before_block_and_enforced``.
    """
    assert "inline" not in md_parser._MD.get_active_rules()["core"]
    assert "block" in md_parser._MD.get_active_rules()["core"], "הפרסור עצמו חייב להישאר"


@pytest.mark.parametrize(
    "source, expected",
    [
        ("# כותרת ATX\n", "כותרת ATX"),
        ("## כותרת ##\n", "כותרת"),
        ("כותרת setext\n===\n", "כותרת setext"),
        ("שורה ראשונה\nשורה שנייה\n---\n", "שורה ראשונה\nשורה שנייה"),
        ("### דפוס 1 — `MissingGreenlet`\n", "דפוס 1 — `MissingGreenlet`"),
        ("# כותרת עם \\# סולמית\n", "כותרת עם \\# סולמית"),
        ("## **מודגש** [x](y)\n", "**מודגש** [x](y)"),
        ("###\n", ""),
    ],
)
def test_the_title_is_the_raw_source_text(source, expected):
    """כל שמונה הצורות מטבלת המדידה. הבקטיקים, ההדגשה, הקישור וה-escape
    נשמרים; ה-``#`` וקו ה-setext מוסרים; רווחים מסביב מקוצצים.
    """
    doc = md_parser.parse_document(source)
    assert [s.title for s in doc.sections] == [expected]


#: כותרת setext רב-שורתית: המקור, והטקסט שהכותרת אמורה לשאת.
#: המדידה שמאחורי כל שורה היא ה-HTML של ``markdown-it-py`` **עצמה** —
#: לא פרשנות שלנו — ושל cmark-gfm, ושניהם מסכימים.
_MULTILINE_SETEXT = [
    ("המשך מוזח בארבעה רווחים", "aaa\n    bbb\n===\n", "aaa\nbbb"),
    ("המשך מוזח בטאב", "aaa\n\tbbb\n===\n", "aaa\nbbb"),
    ("רווח בודד בסוף השורה הראשונה", "aaa \nbbb\n===\n", "aaa\nbbb"),
    ("שני רווחים — hardbreak", "aaa  \nbbb\n===\n", "aaa\nbbb"),
    ("שלוש שורות, שתי הזחות שונות", "aaa\n  bbb\n\tccc\n===\n", "aaa\nbbb\nccc"),
    ("רווח סופי והזחה יחד", "aaa  \n   bbb\n===\n", "aaa\nbbb"),
    # השארית המכוונת: רווח כפול **בתוך** השורה אינו רווח של מעבר שורה,
    # ולכן הוא נשמר — גם ב-markdown-it וגם ב-cmark.
    ("רווח כפול באמצע השורה", "aaa  bbb\n===\n", "aaa  bbb"),
]


@pytest.mark.parametrize("name, source, expected", _MULTILINE_SETEXT)
def test_a_multiline_setext_title_drops_the_whitespace_that_is_not_text(name, source, expected):
    """ההזחה של שורת ההמשך אינה חלק מהכותרת, ואצלנו היא הייתה שורדת.

    זו הייתה סטייה **שלנו** ולא של הספרייה: ה-HTML של ``markdown-it-py``
    עצמה מחזיר ``<h1>aaa\\nbbb</h1>``, כלומר כלל ה-softbreak שלה מוריד
    את הרווחים — והוא חי ב-``inline``, שאנחנו מכבים. כל עוד לא שיחזרנו
    את הכלל הזה, ``token.content`` נשא הזחה שלא הופיעה בשום רינדור,
    והיא הייתה מגיעה למשתמש דרך ``build_toc``.

    נתפס על ידי השוואת הטקסט מול cmark-gfm שנוספה באותו סבב — לפני שהיא
    נוספה, ההשוואה הייתה על רמה ומספר שורה בלבד ולא יכלה לראות את זה.
    """
    doc = md_parser.parse_document(source)
    assert [s.title for s in doc.sections] == [expected], name


def test_the_adornment_is_the_markup_of_the_heading():
    doc = md_parser.parse_document("# א\n\n## ב\n\nsetext\n===\n\nאחר\n---\n")
    assert [s.adornment for s in doc.sections] == ["#", "##", "=", "-"]
    assert all(s.over is False for s in doc.sections)


# ════════════════════════════════════════════════════════════════════
# הכרעה 6 — ``end_line`` מחושב, ולא נלקח מ-``token.map``
# ════════════════════════════════════════════════════════════════════

_NESTED = """## ראשון

a

### תת א

b

### תת ב

c

## שני

d
"""


def test_the_section_ends_before_the_next_heading_at_the_same_or_higher_level():
    doc = md_parser.parse_document(_NESTED)
    by_title = {s.title: s for s in doc.sections}
    assert by_title["תת א"].end_line == by_title["תת ב"].heading_line - 1
    assert by_title["ראשון"].end_line == by_title["שני"].heading_line - 1
    assert by_title["שני"].end_line == len(doc.lines)


def test_token_map_covers_only_the_heading_line_itself():
    """זו הסיבה ש-``end_line`` אינו יכול לבוא מ-``token.map``.

    נמדד: ``map`` הוא ``(1, 1)`` ל-ATX ו-``(1, 3)`` ל-setext רב-שורתי —
    כלומר הוא אינו יודע דבר על גוף הסעיף. אילו ה-``end`` היה נלקח משם,
    "ראשון" היה נגמר בשורה שלו עצמו.
    """
    plain = MarkdownIt("commonmark").disable("inline")
    maps = [t.map for t in plain.parse(_NESTED, {}) if t.type == "heading_open"]
    assert maps[0] == [0, 1], maps
    doc = md_parser.parse_document(_NESTED)
    assert doc.sections[0].end_line > maps[0][1]


# ════════════════════════════════════════════════════════════════════
# הרחבת ה-GFM היחידה שמזיזה כותרת
# ════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize(
    "name, source",
    [
        ("טבלה ואז --- צמוד", "| a | b |\n|---|---|\n| 1 | 2 |\n---\n\n## אחרי\n"),
        ("טבלה ואז === צמוד", "| a | b |\n|---|---|\n| 1 | 2 |\n===\n\n## אחרי\n"),
        ("טבלה בלי גוף ואז ---", "| a | b |\n|---|---|\n---\n\n## אחרי\n"),
    ],
)
def test_a_table_is_a_table_and_not_a_setext_heading(name, source):
    """**זו הרגרסיה שהפריסט ``commonmark`` לבדו מייצר.**

    בלי ``enable("table")`` שורות הטבלה הן פסקה, והקו שאחריהן הופך אותה
    לכותרת setext: מתקבל סעיף שכותרתו היא הטבלה כולה, **והסעיף שמעליו
    נגמר לפני הטבלה במקום אחריה**. הטבלה המחוללת שב-
    ``tests/test_md_parser_oracle.py`` לא כיסתה את המחלקה הזאת, כי היא
    לעולם אינה מציבה שורת תא ושורת מפריד זו אחרי זו — ולכן הצורות האלה
    מקובעות כאן בנפרד, ושם נוספה משפחה שמחוללת אותן.
    """
    sections = md_parser.parse_document(source).sections
    assert [s.title for s in sections] == ["אחרי"], name


def test_only_the_table_extension_is_enabled_on_top_of_commonmark():
    """ארבע ההרחבות האחרות של GFM נבדקו ואינן משנות זיהוי כותרות.

    ``strikethrough`` ו-GFM autolink (``linkify`` ב-``markdown-it``) הן
    inline, ``tagfilter`` נוגע ברינדור, ו-``tasklist`` משנה פריט רשימה
    ולא גבול בלוק. הן נשארות כבויות כדי שלא ידלק כאן שום דבר שלא נמדד.
    """
    block_rules = md_parser._MD.get_active_rules()["block"]
    assert "table" in block_rules
    inline_rules = md_parser._MD.get_active_rules()["inline"]
    assert "strikethrough" not in inline_rules
    # **``linkify`` ולא ``autolink``.** ``autolink`` הוא הכלל של CommonMark
    # ל-``<https://a.b>`` — הוא דלוק, ונשאר דלוק, ואינו ההרחבה של GFM.
    # ההרחבה של GFM (``www.a.b`` הופך לקישור) היא ``linkify``, שיושב
    # **בשני** rulers — ``core`` ו-``inline`` — ושניהם חייבים להיות
    # כבויים. הטענה הקודמת בדקה ``autolink`` ב-``inline2``, ששם הוא לא
    # ישב מעולם — טענה שלא יכלה ליפול. ``enable("linkify")`` מדליק את
    # שניהם, ולכן היא נופלת עליו.
    active = md_parser._MD.get_active_rules()
    assert "linkify" not in active["core"]
    assert "linkify" not in active["inline"]


# ════════════════════════════════════════════════════════════════════
# ערוץ הכשל, ונעיצת התלויות
# ════════════════════════════════════════════════════════════════════

def test_a_file_without_headings_is_an_empty_map_and_not_a_failure():
    doc = md_parser.parse_document("סתם פסקה\n\nועוד אחת\n")
    assert doc.sections == []
    assert doc.lines == ["סתם פסקה", "", "ועוד אחת", ""]


@pytest.mark.parametrize("bad", [None, 17, b"# bytes\n", ["# list"]])
def test_input_that_is_not_a_string_is_refused_in_the_entry(bad):
    """הטקסט מגיע מחוץ לתהליך, ולכן הטיפוס נבדק לפני כל ``.replace``."""
    with pytest.raises(TypeError):
        md_parser.parse_document(bad)


@pytest.mark.parametrize("bad", [None, 17, b"# bytes\n", ["# list"]])
@pytest.mark.parametrize("entry", [md_parser.token_count, md_parser.front_matter_end])
def test_the_two_small_entries_refuse_a_non_string_with_the_modules_own_message(entry, bad):
    """SUGG-019: ``token_count`` ו-``front_matter_end`` עוברים באותו שער כמו ``parse_document``.

    עד עכשיו הן קראו ל-``_MD.parse`` ישירות: ערך שאינו מחרוזת נפל ב-``TypeError``
    של markdown-it, בלי לומר מה התקבל. ה-``match`` הוא מה שמבדיל: ההודעה של
    המודול, לא של הספרייה.
    """
    with pytest.raises(TypeError, match="expects str"):
        entry(bad)


def test_the_two_small_entries_see_past_a_bom_like_the_parser():
    """BOM בתחילת הקובץ הסתיר את בלוק ה-front matter (0 במקום 3) והפך תבליט לפסקה."""
    page = "---\nsummary: x\n---\n\n# T\n"
    assert md_parser.front_matter_end("﻿" + page) == md_parser.front_matter_end(page) == 3
    assert md_parser.token_count("﻿- a\n") == md_parser.token_count("- a\n")


def test_the_two_small_entries_refuse_a_lone_cr_instead_of_disagreeing_with_split():
    """‏``\\r`` בודד: markdown-it סופר אותו כמעבר שורה ו-``split("\\n")`` לא.

    ``front_matter_end`` החזיר 4 על בלוק שה-``---`` הסוגר שלו יושב באינדקס 2
    של ``split("\\n")`` — ו-``scripts/generate_ai_map.py`` היה מדלג על השורה
    הראשונה של הגוף. עכשיו שתי הפונקציות מרימות את החריגה של הכלי, עם מספר
    השורה.
    """
    page = "---\rsummary: x\r---\n\n# T\n"
    for entry in (md_parser.front_matter_end, md_parser.token_count):
        with pytest.raises(md_parser.InconsistentLineEndings) as excinfo:
            entry(page)
        assert excinfo.value.args == (1,)


def test_the_refusals_come_from_the_same_module():
    """המטפל שממיר אותן לתשובת MCP מייבא את כולן ממקום אחד."""
    assert md_parser.TooManySections is doc_sections.TooManySections
    assert md_parser.InconsistentLineEndings is doc_sections.InconsistentLineEndings
    assert md_parser.TooManyLines is doc_sections.TooManyLines
    assert md_parser.TooManyTokens is doc_sections.TooManyTokens


def test_the_two_parsers_export_the_same_names_but_the_markdown_refusals():
    """"בני-החלפה" היא טענה בת-בדיקה, לא משאלה.

    כל שם ש-``rst_parser`` מייצא קיים גם ב-``md_parser``, וההפרש הוא
    **בדיוק** חריגות הסירוב שרק ``md_parser`` מרים. שם שיתווסף לאחד מהם בלי
    השני, ייצוא של אחת מהן מ-``rst_parser`` (שאינו מרים אותן), או ייצוא של
    ``MAX_LINES`` / ``MAX_TOKENS`` (שאין להם מקבילה ב-RST) — מפיל את זה. עד
    #3420 ההפרש כלל גם את ``MAX_SECTIONS``, שהיה רק כאן; מאז הוא מוגדר ב-
    ``doc_sections`` ומיוצא משני הפארסרים, כי הוא ברירת המחדל של שניהם. שתי
    החריגות של #3391 נוספו להפרש.
    """
    from services import rst_parser

    rst, md = set(rst_parser.__all__), set(md_parser.__all__)
    assert rst <= md, f"שמות שרק ב-rst_parser: {sorted(rst - md)}"
    assert md - rst == {"InconsistentLineEndings", "TooManyLines", "TooManyTokens"}


@pytest.mark.parametrize(
    "package, module",
    [("markdown-it-py", "markdown_it"), ("mdit-py-plugins", "mdit_py_plugins")],
)
def test_the_parser_dependencies_are_pinned_directly_in_base_requirements(package, module):
    """``markdown-it-py`` הגיע עד היום רק כתלות עקיפה של ``rich``, בטווח
    פתוח. נעיצה ישירה היא התנאי הראשון מדוח המדידה, והטסט הזה מוודא
    שהיא לא נשמטה ושהיא תואמת למה שבאמת מותקן.
    """
    import importlib.metadata as metadata

    base = (_REPO / "requirements" / "base.txt").read_text(encoding="utf-8")
    found = re.search(rf"^{re.escape(package)}==(\S+)$", base, re.MULTILINE)
    assert found, f"{package} אינו נעוץ ישירות ב-requirements/base.txt"
    assert found.group(1) == metadata.version(package)
    __import__(module)


#: הדרישות שנקראו מהמטא-דאטה של ``myst-parser`` בגרסה שנעוצה ב-
#: ``docs/requirements.txt``. אילוץ, ולא העדפה: הוא זה שקובע כמה גבוה
#: מותר לנעוץ ב-``requirements/base.txt``.
_MYST_PINNED = "5.1.0"
#: **המפרטים כפי שהם כתובים במטא-דאטה של myst-parser** (נקראו ב-
#: ``importlib.metadata.requires("myst-parser")`` על 5.1.0 מותקן,
#: 2026-09-27), ולא הסדרה שגזרנו מהם. ההבדל אינו סגנוני: ``~=4.2`` פירושו
#: ``>=4.2, ==4.*`` ולכן ``4.3.0`` מקיים אותו, ו-``~=0.6`` פירושו
#: ``>=0.6, ==0.*`` ולכן גם ``0.7.0`` מקיים. בדיקה שהשוותה קידומת
#: ``"4.2."`` הייתה דוחה את שניהם ומאשימה את myst-parser בדרישה שאין לו.
_MYST_REQUIRES = {
    "markdown-it-py": "~=4.2",
    "mdit-py-plugins": "~=0.6,>=0.6.1",
}


def _satisfies_myst_requirement(package: str, version: str) -> bool:
    """האם ``version`` מקיים את מה ש-myst-parser דורש מ-``package``.

    **הפרדיקט מחולץ כדי שיהיה מה לשמור עליו.** ``packaging`` הוא
    המימוש הרשמי של PEP 440 והוא מגיע עם pytest, ולכן זמין בכל מקום
    שהטסטים רצים בו בלי להצהיר עליו. לכתוב כאן פרשן מפרטים ביד — או
    להסתפק בהשוואת קידומת, כפי שהיה — הוא בדיוק הכלל-שנכתב-שוב שהענף
    הזה נלחם בו, ולכן ``test_the_pin_check_accepts_every_version_...``
    שומר עליו.
    """
    from packaging.specifiers import SpecifierSet
    from packaging.version import Version

    return Version(version) in SpecifierSet(_MYST_REQUIRES[package])


def test_the_parser_pins_can_be_installed_next_to_the_docs_toolchain():
    """שני קבצי התלויות של הריפו הזה חייבים להיות ברי-התקנה יחד.

    **וזה לא תיאורטי:** ``.github/workflows/documentation-py39.yml``
    מתקין את ``docs/requirements.txt`` ואת ``requirements/production.txt``
    לאותה סביבה. כש-``myst-parser==4.0.1`` היה נעוץ שם הוא דרש
    ``markdown-it-py~=3.0``, ונעיצה ל-4.2.0 כאן נפלה ב-
    ``ResolutionImpossible`` — נמדד. מאז השדרוג (2026-09-27) הכיוון התהפך:
    myst-parser 5.1.0 דורש ``~=4.2``, ונמדד שהתקנה של שתי הקבוצות ברזולוציה
    אחת עוברת ו-``pip check`` נקי.

    .. important::

       **הטסט הזה ייפול כששדרגו את myst-parser, וזו המטרה.** הדרישות
       שב-``_MYST_REQUIRES`` נקראו מהמטא-דאטה של הגרסה שב-
       ``_MYST_PINNED``, ולכן שינוי בצד אחד מחייב לקרוא מחדש את הצד
       השני — ואם הגרסה החדשה דורשת טווח אחר, **צריך** להזיז את הנעיצה
       ב-``requirements/base.txt``, לא להשאיר.
    """
    import importlib.metadata as metadata

    docs = (_REPO / "docs" / "requirements.txt").read_text(encoding="utf-8")
    base = (_REPO / "requirements" / "base.txt").read_text(encoding="utf-8")

    found = re.search(r"^myst-parser==(\S+)$", docs, re.MULTILINE)
    assert found, "myst-parser אינו נעוץ ב-docs/requirements.txt"
    assert found.group(1) == _MYST_PINNED, (
        f"myst-parser עודכן ל-{found.group(1)} — קרא מחדש את הדרישות שלו "
        f"ועדכן את _MYST_REQUIRES יחד עם הנעיצות ב-base.txt"
    )

    for package, requirement in _MYST_REQUIRES.items():
        pinned = re.search(rf"^{re.escape(package)}==(\S+)$", base, re.MULTILINE)
        assert pinned, f"{package} אינו נעוץ ב-requirements/base.txt"
        assert _satisfies_myst_requirement(package, pinned.group(1)), (
            f"{package}=={pinned.group(1)} ב-base.txt אינו מקיים את "
            f"{requirement} ש-myst-parser {_MYST_PINNED} דורש"
        )
        # ומה שבאמת מותקן, כדי שהקובץ והסביבה לא ייפרדו בשקט
        assert metadata.version(package) == pinned.group(1)


def test_the_pin_check_accepts_every_version_myst_parser_allows():
    """הבדיקה למעלה אינה קפדנית מהאילוץ שהיא מצטטת.

    **וזה היה שגוי.** הנוסח הקודם השווה קידומת (``"3.0."``), ולכן דחה
    את ``markdown-it-py 3.1.0`` ואת ``mdit-py-plugins 0.5.0`` — שתיהן
    גרסאות ש-myst-parser 4.0.1 **מתיר**. הודעת הכשל הייתה אומרת
    "אינו מקיים את ~=3.0", טענה שאינה נכונה, ושולחת את המתחזק לחקור
    את החבילה הלא נכונה. (הרשימות למטה עוקבות אחרי ``_MYST_REQUIRES``
    הנוכחי, של myst-parser 5.1.0; הסיפור הוא של 4.0.1.)

    .. note::

       **הטסט הזה אינו נופל על הקוד שלפני התיקון, וזה מכוון.** הפגם
       הישן היה בצורת ההשוואה בתוך הטסט השכן, ולא בקוד ייצור. מה שהוא
       כן עושה הוא לשמור על ``_satisfies_myst_requirement``: כל חזרה
       להשוואת קידומת תפיל אותו. זו ההגנה שאפשר לתת כאן.
    """
    allowed = {
        "markdown-it-py": ["4.2.0", "4.3.0", "4.9.9"],
        "mdit-py-plugins": ["0.6.1", "0.6.2", "0.7.0", "0.9.9"],
    }
    forbidden = {
        "markdown-it-py": ["3.0.0", "4.1.0", "5.0.0"],
        # ``0.6.0`` נדחה בגלל ``>=0.6.1`` — החלק של המפרט שבדיקת קידומת לא הייתה רואה
        "mdit-py-plugins": ["0.5.0", "0.6.0", "1.0.0"],
    }

    for package, requirement in _MYST_REQUIRES.items():
        for version in allowed[package]:
            assert _satisfies_myst_requirement(package, version), (
                f"{package} {version} מקיים את {requirement} ולכן הבדיקה "
                "חייבת לקבל אותו — נוסח שדוחה אותו יאשים את myst-parser בטעות"
            )
        for version in forbidden[package]:
            assert not _satisfies_myst_requirement(package, version), (
                f"{package} {version} אינו מקיים את {requirement}"
            )


def test_the_oracle_is_a_test_dependency_only():
    """``cmarkgfm`` הוא אורקל, לא תלות ייצור. אם הוא ייכנס ל-base הוא
    יותקן בשירות בלי שום קורא — ומי שיראה אותו שם יניח שהוא בשימוש.
    """
    base = (_REPO / "requirements" / "base.txt").read_text(encoding="utf-8")
    dev = (_REPO / "requirements" / "development.txt").read_text(encoding="utf-8")
    assert "cmarkgfm" not in base
    assert re.search(r"^cmarkgfm==\S+$", dev, re.MULTILINE)


# ════════════════════════════════════════════════════════════════════
# סקריפט ההשוואה — מה הוא באמת רואה, ומה קורה כשקובץ אחד מוזר
# ════════════════════════════════════════════════════════════════════

def _load_compare_script():
    """טעינה לפי נתיב, כמו ב-``_load_ai_map_generator``."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "compare_md_parser_for_tests", _REPO / "scripts" / "compare_md_parser_to_cmark.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_compare_script_sees_a_lone_cr_and_survives_one_bad_file(tmp_path, capsys):
    """שני כשלים באותה לולאה, ושניהם שקטים לפני התיקון.

    **הראשון:** ``Path.read_text`` פותח את הקובץ במצב טקסט עם universal
    newlines וממיר כל ``\\r`` ל-``\\n``, ולכן ``InconsistentLineEndings``
    לא יכלה להידלק כאן על שום קובץ — הסקריפט היה מדווח "אפס
    אי-הסכמות" גם על הקלט שהוא קיים כדי לתפוס.

    **והשני:** הדוח נבנה אחרי הלולאה, ולכן קובץ יחיד שאינו UTF-8 היה
    מפיל את הריצה כולה ומוחק גם את מה שכבר נסרק. הסקריפט מכוון על ריפו
    **זר**, ולכן קובץ מוזר הוא המקרה הצפוי ולא החריג.
    """
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a_good.md").write_bytes(b"# \xd7\x90\n\nbody\n\n## \xd7\x91\n")
    (corpus / "b_lone_cr.md").write_bytes(b"# Title\r\r## Sub\r\nbody\n")
    (corpus / "c_not_utf8.md").write_bytes(b"\xff\xfe# broken\n")

    script = _load_compare_script()
    exit_code = script.main([str(corpus)])
    report = capsys.readouterr().out

    # טענות על **מה** שהדוח אומר ולא על הריווח שלו: יישור עמודות הוא
    # קוסמטיקה, וטסט שנשבר ממנו הוא טסט שמתרגלים להתעלם ממנו.
    assert exit_code == 0, "אין אי-הסכמות בקובץ התקין, ולכן הריצה מצליחה"
    assert re.search(r"הושוו\s*1.*סורבו\s*2", report), report
    assert "b_lone_cr.md" in report and "\\r בודד" in report, "ה-CR הבודד חייב להיתפס"
    assert "c_not_utf8.md" in report and "אינו UTF-8" in report
    assert re.search(r"כותרות:\s+2\b", report), "הקובץ התקין חייב להיספר למרות שני הסירובים"


def test_the_compare_script_does_not_call_an_empty_run_a_success(tmp_path, capsys):
    """"אפס אי-הסכמות" על אפס קבצים שהושוו הוא אישור שקרי.

    זה אותו נימוק שכבר כתוב בסקריפט על ריפו בלי קובצי ``.md`` — מספר
    שנראה טוב כי לא נבדק דבר. בלי הבדיקה הזאת, בידוד התקלות לכל קובץ
    היה **יוצר** את הכשל הזה: לפניו ריפו כזה היה מפיל את הריצה בקול.
    """
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "only_bad.md").write_bytes(b"\xff\xfe# broken\n")

    script = _load_compare_script()
    exit_code = script.main([str(corpus)])

    assert exit_code == 1, "ריצה שלא השוותה דבר אינה מצליחה"
    assert "כל הקבצים סורבו" in capsys.readouterr().out


def test_the_compare_script_loads_the_oracle_it_depends_on():
    """``_load_oracle`` מחזיר מודול עם מה ש-``main`` צריך — כשל כאן מצביע על הטוען, לא על ``main``.

    בלי הרישום ב-``sys.modules`` שלושה טסטים אחרים של הסקריפט נופלים, אבל ב-
    ``AttributeError`` מתוך ``dataclasses`` שאינו אומר מילה על הטוען. הטסט הזה נקרא
    בשם של מה שנשבר.
    """
    oracle = _load_compare_script()._load_oracle()
    for name in ("_KNOWN_DIVERGENCES", "_divergence_trigger_lines", "_ours", "_oracle_sections"):
        assert hasattr(oracle, name), name


def test_a_broken_oracle_is_not_left_half_built_in_sys_modules(tmp_path, monkeypatch):
    """טעינה שנכשלת מסירה את הרישום, כמו ש-``import`` רגיל עושה — והחריגה עולה כמו שהיא."""
    broken = tmp_path / "tests"
    broken.mkdir()
    (broken / "test_md_parser_oracle.py").write_text(
        "raise RuntimeError('שבור בכוונה')\n", encoding="utf-8"
    )
    script = _load_compare_script()
    monkeypatch.setattr(script, "_REPO", tmp_path)
    monkeypatch.delitem(sys.modules, "md_parser_oracle", raising=False)

    with pytest.raises(RuntimeError, match="שבור בכוונה"):
        script._load_oracle()

    assert "md_parser_oracle" not in sys.modules


def test_the_compare_script_fails_on_a_known_divergence_trigger_even_when_maps_agree(
    tmp_path, capsys
):
    """הטענה "אף קובץ אמיתי לא מושפע" על ``amir-bug-patterns`` נבדקת בסקריפט.

    ה-CI אינו רואה את הקורפוס הזה, ולכן הבדיקה שם היא הרצה על פי דרישה —
    והיא צריכה ליפול על שורה שמפעילה פער ידוע **גם כשהמפה עדיין מסכימה**:
    ``<source>`` שלמה ולבדה אחרי שורה ריקה היא בלוק HTML בשני הצדדים, אבל
    עריכה אחת שתצמיד אותה לפסקה תהפוך אותה לפער. ובתוך בלוק קוד היא אינה
    נספרת, כמו בסריקה של ``docs/``.
    """
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a_fenced.md").write_text("# א\n\n```html\n<source>\n```\n", encoding="utf-8")

    script = _load_compare_script()
    assert script.main([str(corpus)]) == 0, "תגית בתוך בלוק קוד אינה טריגר"
    report = capsys.readouterr().out
    assert re.search(r"טריגרים:\s+0\b", report), report

    (corpus / "b_after_blank.md").write_text("# א\n\n<source>\n", encoding="utf-8")
    assert script.main([str(corpus)]) == 1, "שורת טריגר מחוץ לקוד מפילה את הריצה"
    report = capsys.readouterr().out
    assert re.search(r"אי-הסכמות:\s+0\b", report), "המפות מסכימות — הנפילה היא מהטריגר בלבד"
    assert re.search(r"טריגרים:\s+1\b", report), report
    assert "b_after_blank.md:3" in report and "source/search" in report, report


# ════════════════════════════════════════════════════════════════════
# טסט הסחיפה — שני העותקים הקיימים בריפו, מול הספרייה עצמה
# ════════════════════════════════════════════════════════════════════
#
# ‏``md_parser`` אינו כותב אף אחד משני הכללים האלה בעצמו: את ה-front
# matter הוא מקבל מהתוסף, ואת ה-``\r`` הבודד הוא בודק בביטוי שזהה
# מילה במילה לזה שבמנתב. מה שנשאר לבדוק הוא **שני העותקים שכבר קיימים
# בריפו** — והאמת שמולה הם נמדדים היא ``markdown-it-py`` עצמו.


def _load_ai_map_generator():
    """טעינה לפי נתיב, כי ``scripts`` אינה חבילה — כמו ב-
    ``tests/test_ai_map_generator.py``."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "generate_ai_map_for_drift", _REPO / "scripts" / "generate_ai_map.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_LINE_ENDING_INPUTS = [
    ("LF", "# A\n\n## B\n"),
    ("CRLF", "# A\r\n\r\n## B\r\n"),
    ("CR בלבד", "# A\r\r## B\r"),
    ("LF עם CR באמצע", "# A\n\n## B\rX\n\n### C\n"),
    ("CR בסוף הקובץ", "# A\n\n## B\r"),
    ("בלי שום CR", "סתם טקסט\n"),
]


@pytest.mark.parametrize("name, text", _LINE_ENDING_INPUTS)
def test_the_lone_cr_rule_matches_markdown_it(name, text):
    """הכלל המשותף של ה-``\\r`` הבודד, מול ההתנהגות שהוא מתאר.

    אמת המידה אינה הכלל אלא ``markdown-it-py``: הכלל שלו,
    ``rules_core/normalize.py`` עם ``\\r\\n?|\\n``, הוא מה שהופך ``\\r``
    בודד לשורה חדשה — ומשם הפער מול ``split("\\n")`` שכל שדות ה-
    ``lines`` ב-MCP נספרים בו. עד #3419 היו כאן שני עותקים (המנתב
    והפארסר) שהטסט השווה ביניהם; מאז יש הגדרה אחת ב-``services/line_endings``,
    והטסט שאחרי זה מוכיח ששני הצרכנים באמת קוראים לה.
    """
    from services import line_endings

    by_rule = bool(line_endings.find_lone_cr(text))

    # האמת: האם ``markdown-it-py`` סופר שורות אחרת מ-``split("\n")``?
    normalized_by_library = re.sub(r"\r\n?|\n", "\n", text)
    normalized_by_us = text.replace("\r\n", "\n")
    by_library = normalized_by_library != normalized_by_us

    assert by_rule == by_library, {"הכלל": by_rule, "הספרייה": by_library}


def test_both_consumers_use_the_shared_lone_cr_rule_and_neither_keeps_a_copy():
    """המנתב והפארסר מייבאים את הכלל מ-``services.line_endings`` — ואף אחד מהם אינו מגדיר אותו מחדש.

    הבדיקה היא על המקור ולא על התנהגות, כי התנהגות זהה היא בדיוק מה ששני
    עותקים מספקים ביום הראשון (R6): מה שצריך לתפוס הוא העותק שיחזור מחר.
    """
    import ast

    from mcp_server import outline as outline_router
    from services import line_endings

    rule = r"\r(?!\n)"
    assert line_endings.CR_WITHOUT_LF.pattern == rule
    for module in (outline_router, md_parser):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert rule not in source, f"{module.__name__} מחזיק עותק משלו של כלל ה-CR הבודד"
        imported = {
            alias.name
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("line_endings")
            for alias in node.names
        }
        assert "find_lone_cr" in imported, f"{module.__name__} אינו מייבא את find_lone_cr"


#: הצורות שבהן נמדד, ב-#3418, מה התוסף רואה — כולל חמש שכלל שנכתב ביד
#: (``scripts/generate_ai_map.py::_body_start``, עד #3419) חלק עליו בהן.
#: העמודה השלישית היא האמת: האם ``mdit_py_plugins.front_matter`` מזהה בלוק.
_FRONT_MATTER_SHAPES = [
    # (שם, טקסט, האם התוסף מזהה בלוק)
    ("רגיל", "---\na: 1\n---\n\n# כותרת\n", True),
    ("סוגר ...", "---\na: 1\n...\n\n# כותרת\n", True),
    ("לא נסגר", "---\na: 1\n\n# כותרת\n", False),
    ("פותח 4 סוגר 3", "----\na: 1\n---\n\n# כותרת\n", False),
    ("ריק", "", False),
    ("פותח רווח בסוף", "--- \na: 1\n---\n\n# כותרת\n", True),
    ("סוגר מוזח 2 רווחים", "---\na: 1\n  ---\n\n# כותרת\n", True),
    # ── חמש הצורות שהכלל שנכתב ביד חלק עליהן, עד #3419 ──
    ("פותח מוזח", "  ---\na: 1\n---\n\n# כותרת\n", False),
    # ארבעה רווחים הם בלוק קוד לפי CommonMark, ולכן התוסף אינו רואה סוגר.
    ("סוגר מוזח 4 רווחים", "---\na: 1\n    ---\n\n# כותרת\n", False),
    ("ארבעה מקפים", "----\na: 1\n----\n\n# כותרת\n", True),
    ("פותח 3 סוגר 4", "---\na: 1\n----\n\n# כותרת\n", True),
    ("פותח עם טקסט", "---title\na: 1\n---\n\n# כותרת\n", True),
]


@pytest.mark.parametrize("name, text, plugin_sees", _FRONT_MATTER_SHAPES)
def test_front_matter_end_is_the_plugins_boundary_on_every_shape(name, text, plugin_sees):
    """``md_parser.front_matter_end`` אומר בדיוק מה שהתוסף אומר — גם בחמש הצורות שהכלל הידני חלק עליהן.

    **הגלגול השני של הטסט שישב כאן.** הקודם — ``..._still_disagree_as_measured``
    — קיבע פער מדוד בין ``_body_start`` של ``generate_ai_map`` לבין התוסף,
    והכריז שנפילתו אחרי סגירת הפער היא תוצאה מכוונת. הפער נסגר ב-#3419:
    הסקריפט קורא את הגבול מהפארסר, והטסט נערך יחד עם השינוי, כפי שה-docstring
    שלו דרש. אמת המידה לא זזה: התוסף עצמו, על פרסר בקרה שנבנה כאן.
    """
    from mdit_py_plugins.front_matter import front_matter_plugin

    probe = MarkdownIt("commonmark").use(front_matter_plugin).disable("inline")
    tokens = probe.parse(text, {})
    saw_block = any(t.type == "front_matter" for t in tokens)
    assert saw_block is plugin_sees, f"התנהגות התוסף השתנתה בצורה {name!r}"
    expected = next((t.map[1] for t in tokens if t.type == "front_matter"), 0)

    assert md_parser.front_matter_end(text) == expected, name
    generator = _load_ai_map_generator()
    assert generator._body_start(text.split("\n")) == expected, (
        f"‏_body_start חולק על התוסף בצורה {name!r} — הפער שנסגר ב-#3419 נפתח מחדש"
    )


def test_the_parser_never_invents_a_section_where_the_plugin_sees_front_matter():
    """הצד שבאמת חשוב לקורא: בכל צורה שהתוסף מזהה כבלוק, אין סעיף מומצא.

    וגם ההפך — בצורה שהתוסף **אינו** מזהה (``---`` מוזח), הכותרת
    ה"מומצאת" היא התנהגות CommonMark נכונה ולא באג שלנו, ולכן היא
    מוצהרת כאן במפורש.
    """
    for name, text, plugin_sees in _FRONT_MATTER_SHAPES:
        if not text:
            continue
        titles = [s.title for s in md_parser.parse_document(text).sections]
        if plugin_sees:
            assert titles == ["כותרת"], (name, titles)
        else:
            assert "כותרת" in titles, (name, titles)


# ════════════════════════════════════════════════════════════════════
# פונקציות העץ המשותפות — על מסמך Markdown, ולא רק על RST
# ════════════════════════════════════════════════════════════════════

# ‏``services/doc_sections.py`` נכתב עבור ``rst_parser`` והיה לו עד עכשיו
# מזין אחד בלבד. הפארסר הזה מזין אותו בצורה שהוא לא ראה קודם: כותרת
# שנושאת **סימון גולמי** (בקטיקים, הדגשה, קישור), וכותרת setext שנפרסת
# על שתי שורות ולכן ה-``title`` שלה מכיל ``\n`` באמצע. ב-RST שתי
# הצורות אינן קיימות.
#
# הטסטים כאן מריצים את כל הפונקציות המשותפות שאין להן אף הרצה כזאת —
# ‏``build_toc``, ‏``find_sections``, ‏``neighbors``, ‏``normalize_title``,
# ‏``section_bounds``, ‏``suggest``, ‏``direct_subsections``. ‏(``section_text``
# כבר מורץ למעלה.) הם נכתבו לפני שנבדק אם משהו נשבר: אם הכול עובר,
# הערך שלהם הוא הקיבוע — שינוי עתידי באחת מהן ייתפס גם מהצד הזה.
_MARKDOWN_SHAPED = """# `code` ו-**bold**

מבוא

## [קישור](https://example.com) בכותרת

תוכן א

כותרת setext
שנפרסת על שתי שורות
---

תוכן ב

### תת-סעיף

תוכן ג
"""


def _shaped() -> doc_sections.Document:
    return md_parser.parse_document(_MARKDOWN_SHAPED)


def test_the_shared_tree_sees_the_markdown_document_as_three_top_levels():
    """קודם המבנה, כי כל השאר נשען עליו."""
    doc = _shaped()
    assert [(s.level, s.title) for s in doc.sections] == [
        (1, "`code` ו-**bold**"),
        (2, "[קישור](https://example.com) בכותרת"),
        (2, "כותרת setext\nשנפרסת על שתי שורות"),
        (3, "תת-סעיף"),
    ]


def test_find_sections_matches_a_title_that_carries_raw_markup():
    """‏``find_sections`` עובר דרך ``normalize_title``, וזה המסלול שנבדק.

    הסימון הגולמי **אינו** מוסר בדרך — מי שמחפש מחפש את מה שכתוב
    בקובץ. מה שכן נסלח הוא רווח כפול, וזה נבדק כאן יחד.
    """
    doc = _shaped()
    found = doc_sections.find_sections(doc, "`code`  ו-**bold**")
    assert [s.level for s in found] == [1]
    assert doc_sections.find_sections(doc, "code ו-bold") == []


def test_a_setext_title_that_spans_two_lines_is_found_by_its_flattened_form():
    """ה-``\\n`` שבתוך הכותרת מתקפל לרווח בנרמול, ולכן חיפוש בשורה אחת תופס.

    זו הצורה שהפארסר הזה מזין ל-``doc_sections`` ו-RST אינו מזין
    לעולם: ב-RST כותרת היא תמיד שורה אחת.
    """
    doc = _shaped()
    flat = "כותרת setext שנפרסת על שתי שורות"
    assert doc_sections.normalize_title(flat) == doc_sections.normalize_title(
        "כותרת setext\nשנפרסת על שתי שורות"
    )
    found = doc_sections.find_sections(doc, flat)
    assert len(found) == 1
    # ‏``adornment`` של setext הוא **תו אחד** ולא הקו המלא, כפי שכבר
    # מקובע ב-``test_the_adornment_is_the_markup_of_the_heading``.
    assert found[0].adornment == "-"


def test_section_bounds_and_direct_subsections_agree_on_where_the_child_starts():
    """שתי הפונקציות מתארות את אותו גבול משני צדדים."""
    doc = _shaped()
    setext = doc_sections.find_sections(doc, "כותרת setext שנפרסת על שתי שורות")[0]
    children = doc_sections.direct_subsections(doc, setext)
    assert [c.title for c in children] == ["תת-סעיף"]

    without = doc_sections.section_bounds(doc, setext, False)
    with_kids = doc_sections.section_bounds(doc, setext, True)
    assert without[1] == children[0].heading_line - 1
    assert with_kids[1] == len(doc.lines)
    # הכותרת עצמה נכללת בטווח, כולל שתי שורות הטקסט שלה וקו ה-``---``.
    body = doc_sections.section_text(doc, setext, False)
    assert body.startswith("כותרת setext\nשנפרסת על שתי שורות\n---")


def test_neighbors_walks_the_two_top_level_twos_and_not_the_child():
    """שכנות היא לפי אותו אב ואותה רמה — כאן שתי ה-``##``."""
    doc = _shaped()
    link, setext, child = doc.sections[1], doc.sections[2], doc.sections[3]

    prev, nxt = doc_sections.neighbors(doc, link)
    assert prev is None
    assert nxt is setext

    prev, nxt = doc_sections.neighbors(doc, setext)
    assert prev is link
    assert nxt is None

    # ל-``תת-סעיף`` אין אחים, ולכן שני הצדדים ריקים.
    assert doc_sections.neighbors(doc, child) == (None, None)


def test_build_toc_carries_the_raw_title_and_a_range_that_holds_the_body():
    """ה-TOC הוא מה שיוצג למשתמש, ולכן הכותרת בו היא המקור הגולמי."""
    doc = _shaped()
    toc = doc_sections.build_toc(doc)
    assert [row["title"] for row in toc] == [s.title for s in doc.sections]
    assert [row["level"] for row in toc] == [1, 2, 2, 3]

    child = toc[3]
    assert child["breadcrumb"] == [
        "`code` ו-**bold**",
        "כותרת setext\nשנפרסת על שתי שורות",
        "תת-סעיף",
    ]
    start, end = child["line_range"]
    assert "תוכן ג" in "\n".join(doc.lines[start - 1:end])
    # הגודל נמדד בבייטים של UTF-8, ולכן על עברית הוא גדול ממספר התווים.
    assert child["approx_bytes"] > end - start


def test_suggest_returns_the_title_as_it_was_written_in_the_file():
    """שאילתה שלא נמצאה מקבלת הצעה — והיא חייבת לחזור עם הסימון הגולמי."""
    doc = _shaped()
    assert doc_sections.find_sections(doc, "תת סעיף") == []
    assert "תת-סעיף" in doc_sections.suggest(doc, "תת סעיף").titles


# ════════════════════════════════════════════════════════════════════
# שתי התקרות — מספר אחד בשני קבצים
# ════════════════════════════════════════════════════════════════════


def test_the_two_ceilings_are_the_same_number():
    """‏``MAX_SECTIONS`` ו-``MAX_SYMBOLS`` מתארים את אותו גבול, ולא נגזרים זה מזה.

    ‏``services`` אינו מייבא מ-``mcp_server`` — הכיוון חד-סטרי ומנומק
    ב-``TooManySections`` — ולכן הערך מוקלד פעמיים, ושתי הפרוזות מפנות
    זו לזו. טסט רשאי לייבא משתי החבילות, וזה המקום היחיד שבו השוויון
    באמת נבדק. בלי הטסט הזה, שינוי באחד מהשניים היה משאיר את השני
    מאחור בשקט — ובדיוק זה מה ששני זוגות המספרים האחרים בענף הזה
    מקובעים מפניו.
    """
    from mcp_server.outline_scanners import _ceiling

    assert md_parser.MAX_SECTIONS == _ceiling.MAX_SYMBOLS


# ════════════════════════════════════════════════════════════════════
# parse_tokens_capped — env של הקורא
# ════════════════════════════════════════════════════════════════════


def test_an_env_used_again_without_a_ceiling_does_not_bring_back_the_old_tokens():
    """רשימת הטוקנים עם התקרה היא של פרסור אחד. עד התיקון היא נשארה ב-``env`` של הקורא, ופרסור נוסף באותו ``env``
    בלי תקרה התקין אותה מחדש (``_install_token_ceiling``): הטוקנים של הפרסור הקודם חזרו בראש הרשימה."""
    env: dict = {}
    first = md_parser.parse_tokens_capped(md_parser._MD, "# ראשון\n\nפסקה.\n", env)
    assert first, "הפרסור הראשון לא החזיר טוקנים"
    assert md_parser._ENV_TOKENS not in env
    again = md_parser.parse_tokens_capped(md_parser._MD, "שני\n", env, max_tokens=None)
    fresh = md_parser.parse_tokens_capped(md_parser._MD, "שני\n", {}, max_tokens=None)
    assert [t.type for t in again] == [t.type for t in fresh] == ["paragraph_open", "inline", "paragraph_close"]
