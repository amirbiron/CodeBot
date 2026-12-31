"""הכללים של הקופסה שסביב כתובת בקישור (``.url-link``): קיימים בכל גיליון שמשטח נשען עליו, וזהים.

**למה טקסט ולא דפדפן.** הסדר והיישור על המסך נמדדים בכרומיום (``tests/test_url_link_browser.py``,
``tests/test_sticky_url_link_browser.py``), וב-CI אין דפדפן והן מדולגות. הקובץ הזה רץ ב-CI, ושומר על מה שהמדידה קבעה: בלי
``inline-block`` כתובת שנשברת לכמה שורות מתחילה בכל שורה ממקום אחר, ובלי כלל הקו החוצה כתובת במשימה שסומנה ובתוך ``~~...~~``
נשארת בלי הקו שלה.

**הגיליונות.** ``markdown-enhanced.css`` נטען מ-``base.html`` ונכנס לתצוגה של פתק בתוך Claude; לקובץ המיוצא ולקישורי השיתוף
גיליון משלהם, ``export/_editor_export_styles.css``, שנבדק כאן מתוך השלד כפי שהשרת מרנדר אותו.
"""

from __future__ import annotations

import re
from pathlib import Path

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _css_rules import css_rules
from test_mermaid_pie_legend_rule import _export_skeleton_css

REPO = Path(__file__).resolve().parent.parent
CSS_DIR = REPO / "webapp" / "static" / "css"

#: כל הכללים של הקופסה במסמך. **רשימה סגורה:** ``max-width`` ו-``overflow-wrap`` על הקופסה נמדדו ונפסלו — ההסבר ליד הכלל
#: ב-``markdown-enhanced.css`` — ולכן גם הצהרה שנוספת מפילה כאן.
DOCUMENT_RULES = {
    ".url-link": {"display": "inline-block", "text-align": "start"},
    "s .url-link": {"text-decoration": "line-through"},
    "mark .url-link": {"display": "inline"},
}
NOTE_RULES = {".sticky-task-box:checked + .sticky-task-text .url-link": {"text-decoration": "line-through"}}


def _url_link_rules(css: str) -> dict[str, dict[str, str]]:
    return {selector: declarations for selector, declarations in css_rules(css) if ".url-link" in selector}


def test_the_box_has_the_same_rules_on_every_surface():
    assert _url_link_rules((CSS_DIR / "markdown-enhanced.css").read_text(encoding="utf-8")) == DOCUMENT_RULES
    assert _url_link_rules(_export_skeleton_css()) == DOCUMENT_RULES, "הקובץ המיוצא וקישורי השיתוף"


def test_a_checked_task_in_a_note_strikes_through_its_address():
    assert _url_link_rules((CSS_DIR / "sticky-md-render.css").read_text(encoding="utf-8")) == NOTE_RULES


def test_the_class_in_the_stylesheets_is_the_one_the_code_writes():
    source = (REPO / "webapp" / "static" / "js" / "utils" / "rtl-code.js").read_text(encoding="utf-8")
    assert re.findall(r"URL_LINK_CLASS = '([^']+)'", source) == ["url-link"]


def test_the_view_inside_claude_carries_the_stylesheets_and_the_rule():
    """הדף של פתק בתוך Claude בונה את עצמו מרשימת קבצים, ולא מ-``base.html``."""
    from mcp_server import note_view

    page = note_view.build_note_view().html
    assert "URL_LINK_CLASS = 'url-link'" in page
    for selector in (*DOCUMENT_RULES, *NOTE_RULES):
        assert selector in page, selector
