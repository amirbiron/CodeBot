"""הכללים של תאי טבלה לפי ``data-md-cell``: קיימים בשני הגיליונות שמשטח נשען עליהם, זהים, ולפי אותם שמות שהתוסף כותב.

**למה טקסט ולא דפדפן.** מה נשבר ומה נגלל נמדד בכרומיום (``tests/test_table_cells_browser.py``), וב-CI אין דפדפן. הקובץ הזה רץ
ב-CI, ושומר על מה שהמדידה קבעה: מספר לא נשבר בשום מסך, ומ-768 פיקסלים ומעלה גם תא קצר לא נשבר ותא ארוך לא נדחס.

**הגיליונות.** ``md-content-layout.css`` — תצוגת המסמך והתצוגה החיה; ``export/_editor_export_styles.css`` — הקובץ המיוצא וקישורי
השיתוף, שנבדק מתוך השלד כפי שהשרת מרנדר אותו.
"""

from __future__ import annotations

import re
from pathlib import Path

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _css_rules import css_rules
from test_mermaid_pie_legend_rule import _export_skeleton_css

REPO = Path(__file__).resolve().parent.parent
STATIC = REPO / "webapp" / "static"

ON_EVERY_SCREEN = {'[data-md-cell="number"]': {"white-space": "nowrap"}}
#: 18rem הוכרע עם המשתמש: ב-20rem טבלה של שתי עמודות טקסט נגללה בטאבלט בשביל 17 פיקסלים.
FROM_TABLET = {'[data-md-cell="short"]': {"white-space": "nowrap"}, '[data-md-cell="long"]': {"min-width": "18rem"}}

_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
#: ``@media`` שיש בו רק כללים, בלי קינון נוסף.
_MEDIA = re.compile(r"@media\s*([^{]+)\{((?:[^{}]*\{[^{}]*\})*[^{}]*)\}", re.DOTALL)


def _by_condition(css: str) -> list[tuple[str, list[tuple[str, dict[str, str]]]]]:
    """הכללים לפי התנאי של ה-``@media`` שסביבם; התנאי ריק למה שמחוץ לו."""
    css = _COMMENT.sub("", css)
    parts = [("", _MEDIA.sub("", css)), *((" ".join(q.split()), body) for q, body in _MEDIA.findall(css))]
    return [(condition, list(css_rules(body))) for condition, body in parts]


def _cell_rules(css: str) -> dict[str, dict[str, dict[str, str]]]:
    """``{תנאי: {בורר בלי #md-content: הצהרות}}`` לכל כלל שמזכיר ``data-md-cell``; התנאי ריק מחוץ ל-``@media``."""
    found: dict[str, dict[str, dict[str, str]]] = {}
    for condition, rules in _by_condition(css):
        for selector, declarations in rules:
            if "data-md-cell" in selector:
                found.setdefault(condition, {})[selector.removeprefix("#md-content ")] = declarations
    return found


def test_the_cell_rules_are_the_same_in_the_document_and_in_the_exported_file():
    # ``screen``: בהדפסה אין גלילה, ומה שלא נשבר נחתך (``test_the_printed_file_cuts_nothing`` ב-``test_table_cells_browser.py``)
    expected = {"screen": ON_EVERY_SCREEN, "screen and (min-width: 768px)": FROM_TABLET}
    assert _cell_rules((STATIC / "css" / "md-content-layout.css").read_text(encoding="utf-8")) == expected
    assert _cell_rules(_export_skeleton_css()) == expected, "הקובץ המיוצא וקישורי השיתוף"


def test_no_rule_sets_the_direction_of_a_cell():
    """``direction`` על תא גובר בשקט על ה-``dir="auto"`` שלו (``md-auto-dir-plugin.js``)."""
    for css in ((STATIC / "css" / "md-content-layout.css").read_text(encoding="utf-8"), _export_skeleton_css()):
        cells = [d for s, d in css_rules(css) if "data-md-cell" in s or re.search(r"\b(td|th)$", s)]
        assert cells and not any("direction" in d for d in cells), cells


def test_the_marks_in_the_stylesheets_are_the_ones_the_plugin_writes():
    source = (STATIC / "js" / "md-auto-dir-plugin.js").read_text(encoding="utf-8")
    body = source[source.index("function cellFit(") : source.index("function autoDir(")]
    written = set(re.findall(r"'(number|short|long)'", body))
    styled = {re.search(r'"(\w+)"', s).group(1) for s in (*ON_EVERY_SCREEN, *FROM_TABLET)}
    assert written == styled == {"number", "short", "long"}


def test_the_export_wraps_every_table_in_the_box_that_scrolls():
    source = (STATIC / "js" / "live-preview.js").read_text(encoding="utf-8")
    assert "scroller.className = 'md-table-scroll'" in source
    scrolls = {
        condition for condition, rules in _by_condition(_export_skeleton_css())
        for selector, declarations in rules if selector == ".md-table-scroll" and "overflow-x" in declarations
    }
    assert scrolls == {"screen"}
    assert dict(css_rules(_export_skeleton_css()))[".md-table-scroll > table"] == {"margin": "0", "box-shadow": "none"}
