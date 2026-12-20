"""הפירוק של מסמך ליחידות והקטע שנבנה מהן — ``services/search_excerpt.py``.

**החוזה:** הקטע של קובץ Markdown בנוי מיחידות שלמות של המסמך סביב ההתאמה, עד ``EXCERPT_TARGET_CHARS`` תווים, ויחידה
ארוכה מהתקציב מצטמצמת בלי להישבר — טבלה עם שורת הכותרות והמפריד, רשימה בפריטים שלמים, בלוק קוד בתוך גדר פתוחה
וסגורה עם אותה שפה — עם ``OMITTED`` במקום שבו הושמטו שורות. קובץ אחר מקבל ``CODE_CONTEXT_LINES`` שורות שלמות מעל
ההתאמה ומתחתיה. כל מקרה נבדק על הטקסט שחוזר, ובמקרים של מבנה — גם על מה שהפרסר של הקטעים קורא ממנו: קטע שנחתך
שבור היה מתפרסר אחרת.
"""

from __future__ import annotations

import pytest

from services import md_parser
from services import search_excerpt as sx
from services.search_excerpt import Mark, MatchSpot, OMITTED, build_excerpt


def _at(content: str, needle: str) -> MatchSpot:
    return MatchSpot.at_offset(content, content.index(needle))


def _md(content: str, needle: str, **kwargs):
    return build_excerpt(content, markdown=True, spot=_at(content, needle), mark=Mark("literal", (needle,)), **kwargs)


def _kinds(text: str):
    """סוגי הבלוקים ברמה העליונה של ``text``, לפי הפרסר של הקטעים — כדי לוודא שהקטע לא נשבר."""
    tokens = md_parser.parse_tokens_capped(sx._EXCERPT_MD, text, {})
    return [t.type for t in tokens if t.level == 0 and t.nesting >= 0 and t.type not in ("inline",)]


LONG_PARAGRAPH = "\n\n".join(f"פסקה מספר {i}, עם מספיק מילים כדי שתתפוס מקום בתקציב של הקטע." for i in range(40))


def test_a_match_in_the_middle_of_a_long_table_keeps_the_header_and_the_separator():
    rows = "\n".join(f"| שורה {i} | ערך {i} |" for i in range(300))
    doc = f"# טבלה\n\n| שם | ערך |\n|---|---|\n{rows}\n\nאחרי.\n"
    text = _md(doc, "שורה 150 ").text
    lines = text.split("\n")
    assert lines[:2] == ["| שם | ערך |", "|---|---|"]
    assert "| שורה 150 | ערך 150 |" in lines
    assert lines[2] == f"| {OMITTED} |" and lines[-1] == f"| {OMITTED} |"
    assert len(text) <= sx.EXCERPT_TARGET_CHARS + 50
    assert _kinds(text) == ["table_open"], "הקטע אינו טבלה אחת"


def test_a_match_in_the_middle_of_a_long_code_block_stays_inside_an_open_and_closed_fence():
    body = "\n".join(f"value_{i} = {i}" for i in range(400))
    doc = f"## קוד\n\n```python\n{body}\n```\n\nאחרי.\n"
    text = _md(doc, "value_200 ").text
    lines = text.split("\n")
    opening = lines.index("```python")
    assert lines[-1] == "```", "הגדר לא נסגרה בסוף הקטע"
    assert lines[opening + 1] == OMITTED and lines[-2] == OMITTED
    assert "value_200 = 200" in lines
    assert "fence" in _kinds(text) and _kinds(text)[-1] == "fence"


def test_an_unclosed_fence_that_was_cut_gets_a_closing_line_with_the_same_marker():
    body = "\n".join(f"line_{i}" for i in range(400))
    doc = f"~~~~ js\n{body}\n"
    lines = _md(doc, "line_100\n").text.split("\n")
    assert lines[0] == "~~~~ js" and lines[-1] == "~~~~"
    assert _kinds("\n".join(lines)) == ["fence"]


def test_a_match_inside_a_container_keeps_the_container_whole_around_it():
    """הטבלה בסוף ``::: note`` לא בולעת את ה-``:::`` הסוגר — הפרסר מכיר קופסאות, כמו הדפדפן."""
    rows = "\n".join(f"| שורה {i} | ערך {i} |" for i in range(200))
    doc = f"::: note כותרת\n| א | ב |\n|---|---|\n{rows}\n:::\n\nאחרי.\n"
    text = _md(doc, "שורה 120 ").text
    lines = text.split("\n")
    assert lines[0] == "::: note כותרת" and lines[-1] == ":::"
    assert "| שורה 120 | ערך 120 |" in lines
    tokens = md_parser.parse_tokens_capped(sx._EXCERPT_MD, text, {})
    top = [t.type for t in tokens if t.level == 0]
    assert top == ["container_open", "container_close"], "הקופסה לא נשארה בלוק אחד"


def test_a_container_without_the_new_parser_would_swallow_the_closing_line():
    """הבקרה של הטענה שבטסט הקודם: בפרסר בלי קופסאות (``md_parser._MD``) שורת ה-``:::`` היא עוד שורה בטבלה."""
    doc = "::: note\n| א | ב |\n|---|---|\n| 1 | 2 |\n:::\n"
    tokens = md_parser._MD.parse(doc)
    table = next(t for t in tokens if t.type == "table_open")
    assert table.map == [1, 5], table.map
    excerpt_tokens = md_parser.parse_tokens_capped(sx._EXCERPT_MD, doc, {})
    table = next(t for t in excerpt_tokens if t.type == "table_open")
    assert table.map == [1, 4], table.map


def test_a_match_in_a_nested_list_keeps_whole_top_level_items_and_their_numbers():
    # תת-הפריטים בהזחה של ארבעה רווחים: מקוננים גם תחת "9." וגם תחת "99." (הזחת התוכן 3 ו-4).
    items = "\n".join(f"{i}. פריט {i}\n    - תת פריט {i}א\n    - תת פריט {i}ב" for i in range(1, 100))
    doc = f"## רשימה\n\n{items}\n"
    text = _md(doc, "תת פריט 60ב").text
    lines = text.split("\n")
    first_item = next(line for line in lines if line[:1].isdigit())
    assert first_item != "1. פריט 1", "הרשימה התחילה מהפריט הראשון — לא צומצמה סביב ההתאמה"
    assert "60. פריט 60" in lines and "    - תת פריט 60א" in lines and "    - תת פריט 60ב" in lines
    assert lines[0] == OMITTED and lines[-1] == OMITTED
    tokens = md_parser.parse_tokens_capped(sx._EXCERPT_MD, text, {})
    ordered = next(t for t in tokens if t.type == "ordered_list_open")
    assert ordered.attrGet("start") == int(first_item.split(".")[0])


def test_a_paragraph_of_thousands_of_characters_stays_whole():
    paragraph = " ".join(f"מילה{i}" for i in range(900))
    doc = f"# כותרת\n\nפתיחה.\n\n{paragraph}\n\nסוף.\n"
    excerpt = _md(doc, "מילה450 ")
    assert paragraph in excerpt.text.split("\n")
    assert excerpt.render is True and excerpt.source_reason is None


def test_a_unit_longer_than_the_ceiling_is_shown_as_source_around_the_match():
    paragraph = " ".join(f"word{i}" for i in range(6000))
    doc = f"# כותרת\n\n{paragraph}\n"
    excerpt = _md(doc, "word3000 ")
    assert excerpt.render is False and excerpt.source_reason == "too_long"
    assert "word3000" in excerpt.text
    assert len(excerpt.text) <= 3 * sx.MAX_LINE_CHARS


def test_a_match_in_a_heading_shows_the_heading_inside_the_excerpt_and_not_above_it():
    doc = "# ראשי\n\nפתיחה.\n\n## הסעיף המבוקש\n\nתוכן הסעיף.\n"
    excerpt = _md(doc, "המבוקש")
    assert "## הסעיף המבוקש" in excerpt.text.split("\n")
    assert excerpt.heading == ""


def test_the_section_heading_comes_from_the_raw_source():
    doc = "# ראשי\n\n## הסעיף של `קוד` ו**הדגשה**\n\n" + LONG_PARAGRAPH + "\n\nהשורה המבוקשת.\n"
    excerpt = _md(doc, "המבוקשת")
    assert excerpt.heading == "הסעיף של `קוד` ו**הדגשה**"


def test_a_document_without_headings_has_no_heading():
    doc = LONG_PARAGRAPH + "\n\nהשורה המבוקשת.\n"
    excerpt = _md(doc, "המבוקשת")
    assert excerpt.heading == "" and "השורה המבוקשת." in excerpt.text


@pytest.mark.parametrize("needle", ["השורה הראשונה", "השורה האחרונה"])
def test_a_match_in_the_first_or_last_line(needle):
    doc = "השורה הראשונה.\n\n" + LONG_PARAGRAPH + "\n\nהשורה האחרונה."
    excerpt = _md(doc, needle)
    assert needle in excerpt.text
    assert len(excerpt.text) <= sx.EXCERPT_TARGET_CHARS


def test_neighbours_are_whole_units_within_the_budget():
    doc = LONG_PARAGRAPH
    text = _md(doc, "פסקה מספר 20,").text
    paragraphs = text.split("\n\n")
    assert all(p in doc.split("\n\n") for p in paragraphs), "יחידה שכנה נחתכה"
    assert 1_000 < len(text) <= sx.EXCERPT_TARGET_CHARS


def test_a_blockquote_that_is_too_long_keeps_its_prefix_on_the_omitted_line():
    quote = "\n>\n".join(f"> ציטוט {i}, שורה ארוכה מספיק כדי לתפוס מקום בתקציב של הקטע." for i in range(80))
    doc = f"{quote}\n"
    lines = _md(doc, "ציטוט 40,").text.split("\n")
    assert f"> {OMITTED}" in lines
    assert all(line.startswith(">") for line in lines)


def test_link_definitions_outside_the_excerpt_are_sent_apart():
    definition = '[ref]: https://example.com/a?b=1 "כותרת עם \\"מרכאות\\""'
    doc = "פסקה עם [קישור][Ref] ו-[^1].\n\n" + LONG_PARAGRAPH + "\n\n" + definition + "\n"
    excerpt = _md(doc, "פסקה עם")
    assert "[ref]:" not in excerpt.text
    assert excerpt.definitions == '[Ref]: <https://example.com/a?b=1> "כותרת עם \\"מרכאות\\""'


def test_a_parser_refusal_is_a_source_excerpt_and_not_an_error():
    doc = "שורה אחת\rשורה עם cr בודד\nשורה שלישית\n"
    excerpt = build_excerpt(doc, markdown=True, spot=MatchSpot.at_line(1), mark=Mark())
    assert excerpt.render is False and excerpt.source_reason == "parser_refused"
    assert "שורה שלישית" in excerpt.text


def test_after_the_budget_markdown_is_shown_as_source():
    budget = sx.ExcerptBudget(seconds=0.0)
    doc = "# כותרת\n\nשורה עם המילה.\n"
    first = budget.build(doc, markdown=True, spot=_at(doc, "המילה"), mark=Mark())
    assert first.render is False and first.source_reason == "budget"
    code = budget.build("x = 1\n", markdown=False, spot=None, mark=Mark())
    assert code.kind == "code"


def test_a_code_file_gets_three_whole_lines_above_and_below():
    lines = [f"line {i} " + "y" * 80 for i in range(50)]
    doc = "\n".join(lines)
    excerpt = build_excerpt(doc, markdown=False, spot=MatchSpot.at_line(25), mark=Mark())
    assert excerpt.text.split("\n") == lines[22:29]


def test_a_very_long_line_is_cut_around_the_match():
    doc = "a = 1\n" + "x" * 50_000 + "NEEDLE" + "z" * 50_000 + "\nb = 2\n"
    excerpt = build_excerpt(doc, markdown=False, spot=_at(doc, "NEEDLE"), mark=Mark())
    match_line = excerpt.text.split("\n")[1]
    assert "NEEDLE" in match_line
    assert match_line.startswith(OMITTED) and match_line.endswith(OMITTED)
    assert len(match_line) <= sx.MAX_LINE_CHARS + 2


def test_without_a_location_the_head_of_the_file_is_shown():
    doc = "\n".join(f"line {i}" for i in range(30))
    excerpt = build_excerpt(doc, markdown=False, spot=None, mark=Mark())
    assert excerpt.text.split("\n") == [f"line {i}" for i in range(2 * sx.CODE_CONTEXT_LINES + 1)]


def test_a_chunk_line_counted_by_splitlines_is_translated_to_the_excerpt_lines():
    """``splitlines`` מפצל גם על U+2028 ועל מעבר דף. בלי התרגום הקטע של נתח שאחריהם היה זז."""
    content = "א\u2028ב\r\nג\x0cד\rהשורה של הנתח\nסוף\n"
    # בספירה של ``splitlines``: א, ב, ג, ד, השורה של הנתח — שורה 5.
    assert content.splitlines()[4] == "השורה של הנתח"
    assert sx.line_of_splitline(content, 5) == 2
    assert sx.split_lines(content)[2] == "השורה של הנתח"


@pytest.mark.parametrize(
    ("content", "needle", "line", "column"),
    [
        ("a\nb\nזה כאן", "כאן", 2, 3),
        ("a\r\nb\r\nזה כאן", "כאן", 2, 3),
        ("a\rb\rזה כאן", "כאן", 2, 3),
        ("a\r\nb", "\n", 0, 1),
    ],
)
def test_the_line_model_is_the_one_the_card_shows(content, needle, line, column):
    """``\\r\\n``, ``\\r`` בודד ו-``\\n`` — כל אחד מעבר שורה אחד (``_LINE_BREAK``). ההיסט של ה-``\\n`` שבתוך
    ``\\r\\n`` שייך לשורה שה-``\\r`` מסיים, ולא לשורה הבאה."""
    spot = _at(content, needle)
    assert (spot.first_line, spot.column) == (line, column)
    if needle.strip():
        assert sx.split_lines(content)[line][column:].startswith(needle)


def test_a_span_ends_on_the_line_of_its_last_character():
    content = "first\nstart_x\nmiddle\nend_x\nafter\n"
    start = content.index("start_x")
    end = content.index("end_x") + len("end_x")
    assert MatchSpot.span(content, start, end) == MatchSpot(1, 3, 0)
    # התאמה שנגמרת במעבר השורה — שייכת לשורה שהוא מסיים.
    assert MatchSpot.span(content, start, content.index("middle")) == MatchSpot(1, 1, 0)


def test_a_definition_inside_an_omitted_list_item_is_sent_apart():
    """ההגדרה של ``[r]`` בתוך פריט רשימה שהצמצום השמיט. היא הייתה בטווח השורות של הקטע, ולכן עד התיקון היא נחשבה
    כאילו היא בקטע: לא נשלחה, והקישור הוצג כטקסט עם סוגריים. מה שבקטע נקבע עכשיו בפרסור של הקטע עצמו."""
    items = "\n".join(f"- פריט {i}, עם מספיק מילים כדי לתפוס מקום בתקציב של הקטע הזה." for i in range(60))
    doc = f"- פריט ההגדרה\n\n  [r]: https://example.com/r\n\n{items}\n- הפריט עם [הקישור][r] בסוף\n"
    excerpt = _md(doc, "הפריט עם")
    assert "[r]:" not in excerpt.text, "ההגדרה בקטע — הטסט לא בודק השמטה"
    assert OMITTED in excerpt.text.split("\n")
    assert excerpt.definitions == "[r]: <https://example.com/r>"


def test_a_definition_that_stays_in_the_excerpt_is_not_sent_again():
    doc = "פסקה עם [קישור][r].\n\n[r]: https://example.com/r\n"
    excerpt = _md(doc, "פסקה עם")
    assert "[r]: https://example.com/r" in excerpt.text.split("\n")
    assert excerpt.definitions == ""


def test_the_container_types_are_the_ones_of_the_browser_renderer():
    """``CONTAINER_TYPES`` הוא עותק של ``containerTypes`` ב-``live-preview.js`` — אותם סוגים, באותו סדר."""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parent.parent / "webapp/static/js/live-preview.js").read_text(encoding="utf-8")
    block = re.search(r"const containerTypes = \[(.*?)\];", source, re.DOTALL)
    assert block, "לא נמצא containerTypes ב-live-preview.js"
    assert tuple(re.findall(r"'([a-z]+)'", block.group(1))) == sx.CONTAINER_TYPES


def test_a_regex_mark_is_what_the_pattern_finds_in_the_excerpt():
    import re

    mark = Mark("literal", (), pattern=re.compile(r"item_\d+", re.IGNORECASE))
    shown = mark.shown_in("item_1 and ITEM_2, item_1 again\n" + " ".join(f"item_{i}" for i in range(3, 30)))
    assert shown.terms[:2] == ("item_1", "ITEM_2") and len(shown.terms) == sx.MARK_TERMS_MAX
    assert shown.pattern is None, "התבנית לא נשלחת"


def test_literal_terms_get_the_line_breaks_of_the_excerpt():
    assert Mark("literal", ("a\r\nb", "c\rd", "a\nb")).shown_in("").terms == ("a\nb", "c\nd")
