"""הכלל של המקרא בתרשים עוגה ב-Mermaid: נמצא בגיליון של כל משטח שמצייר תרשימים, ומה שהוא מניח על Mermaid עדיין נכון.

**הכלל.** ``svg[aria-roledescription="pie"] .legend text`` עם ``direction: rtl`` ו-``text-anchor: end``: תווית במקרא
נתלית ליד ריבוע הצבע שלה ונמשכת ממנו ימינה, ולא שמאלה לתוך העוגה. ההסבר המלא בהערה שמעל הכלל ב-
``webapp/static/css/md-content-layout.css``. המדידה בדפדפן היא ``tests/test_mermaid_pie_legend_browser.py``, ש-CI מדלג
עליו כי אין בו Chromium. הקובץ הזה רץ ב-CI.

**הגיליונות.** כל משטח טוען גיליון אחר, ולכן הכלל כתוב בכל אחד מהם, כמו היישור של תאי טבלה
(``docs/markdown_style_guide.rst``): ``md-content-layout.css`` לתצוגת המסמך ולתצוגה החיה, ``markdown-preview.css``
לדפדפן הריפו, ו-``export/_editor_export_styles.css`` לקובץ המיוצא ולקישורי השיתוף. כאן נבדק שהכלל זהה בשלושתם, ושכל
עמוד באמת טוען את הגיליון שלו. בקובץ המיוצא נבדק השלד כפי שהשרת מרנדר אותו, ולא הקובץ שהוא כולל.

**ההנחות על Mermaid.** הכלל נשען על שלושה דברים שבאים מ-Mermaid ולא מהריפו, וכאן הם נקראים מהקוד של Mermaid שממנו
נבנה ``mermaid.bundle.js`` (``mermaid@11.12.0``, ב-``node_modules`` ששמור בגיט). לא מהבאנדל עצמו: הוא מכווץ, והשמות נמחקו
בו; ``tests/static-bundles-fresh.test.js`` מוודא שהבאנדל שבריפו נבנה מהקוד הזה. ה-SVG של עוגה מסומן ``aria-roledescription="pie"``; כל שורה
במקרא היא ``g.legend`` עם ``text`` במרחק ``LEGEND_SPACING`` מימין לריבוע; ול-``text`` הזה אין ``text-anchor`` ואין
``direction`` משל Mermaid. העיצוב ש-Mermaid מכניס לתרשים נכתב תחת ``#<מזהה התרשים>``, ולכן ``text-anchor`` שהיה נוסף שם
היה גובר על הכלל בספציפיות. שדרוג של Mermaid ששינה אחד מהשלושה יפיל את הקובץ הזה, ולא יעבור בשקט.
"""

from __future__ import annotations

import re
from pathlib import Path

from flask import Flask

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _css_rules import css_rules

REPO = Path(__file__).resolve().parent.parent
CSS_DIR = REPO / "webapp" / "static" / "css"
TEMPLATES_DIR = REPO / "webapp" / "templates"
#: קובצי ה-ESM ש-esbuild בונה מהם את ``mermaid.bundle.js`` (``exports`` של החבילה מפנה ל-``dist/mermaid.core.mjs``).
MERMAID_DIST = REPO / "node_modules" / "mermaid" / "dist"

SELECTOR = 'svg[aria-roledescription="pie"] .legend text'
DECLARATIONS = {"direction": "rtl", "text-anchor": "end"}

_STYLE = re.compile(r"<style\b[^>]*>(.*?)</style>", re.DOTALL)


def _export_skeleton_css() -> str:
    """ה-CSS של השלד של הקובץ המיוצא, כפי שהשרת מרנדר אותו — כל בלוקי ה-``<style>``."""
    from services.styled_export_service import get_export_theme, render_editor_export_skeleton

    app = Flask(__name__, template_folder=str(TEMPLATES_DIR))
    with app.app_context():
        html = render_editor_export_skeleton(get_export_theme("pen-paper-coffee"))
    return "\n".join(_STYLE.findall(html))


def _rules_for(css: str) -> list[dict[str, str]]:
    return [declarations for selector, declarations in css_rules(css) if selector == SELECTOR]


def test_the_rule_is_the_same_in_every_stylesheet_that_draws_diagrams():
    sheets = {
        "md-content-layout.css": (CSS_DIR / "md-content-layout.css").read_text(encoding="utf-8"),
        "markdown-preview.css": (CSS_DIR / "markdown-preview.css").read_text(encoding="utf-8"),
        "השלד של הקובץ המיוצא": _export_skeleton_css(),
    }
    for name, css in sheets.items():
        assert _rules_for(css) == [DECLARATIONS], f"{name}: {_rules_for(css)}"


def test_each_surface_loads_the_stylesheet_with_the_rule():
    """תצוגת המסמך, עמודי העורך ודפדפן הריפו טוענים את הגיליון שהכלל יושב בו. הקובץ המיוצא — בטסט שלמעלה, מהשלד."""

    def links(template: str, sheet: str) -> bool:
        text = (TEMPLATES_DIR / template).read_text(encoding="utf-8")
        return f"filename='css/{sheet}'" in text

    def includes(template: str, partial: str) -> bool:
        return f'{{% include "{partial}" %}}' in (TEMPLATES_DIR / template).read_text(encoding="utf-8")

    assert links("md_preview.html", "md-content-layout.css")
    assert links("_live_preview_styles.html", "md-content-layout.css")
    for page in ("markdown_editor.html", "edit_file.html", "upload.html"):
        assert includes(page, "_live_preview_styles.html"), page
    assert links("repo/base_repo.html", "markdown-preview.css")


def _mermaid_source() -> str:
    files = [MERMAID_DIST / "mermaid.core.mjs", *sorted((MERMAID_DIST / "chunks" / "mermaid.core").glob("*.mjs"))]
    assert len(files) > 1, "קובצי ה-chunks של Mermaid לא נמצאו — המבנה של החבילה השתנה"
    return "\n".join(f.read_text(encoding="utf-8") for f in files)


def test_mermaid_marks_a_pie_svg_with_its_diagram_type():
    """הבורר נשען על ``aria-roledescription``: Mermaid שם על ה-SVG את סוג התרשים, ולעוגה הסוג הוא ``pie``."""
    source = _mermaid_source()
    setter = re.search(r"function setA11yDiagramInfo\((\w+), diagramType\) \{(.*?)\n\}", source, re.DOTALL)
    assert setter, "אין ב-Mermaid את setA11yDiagramInfo"
    assert f'{setter.group(1)}.attr("aria-roledescription", diagramType)' in setter.group(2), setter.group(0)
    assert re.search(r'var (id\d*) = "pie";\s*var detector\d* = ', source), "סוג התרשים של עוגה אינו pie"


def test_mermaid_places_the_legend_text_after_the_square_without_an_anchor():
    """הכלל מניח ש-``text`` במקרא מתחיל מימין לריבוע ונשען על ברירת המחדל של ``text-anchor``, בלי ערך משל Mermaid."""
    source = _mermaid_source()
    assert source.count('legend.append("text")') == 1
    start = source.index('legend.append("text")')
    end = source.find("const longestTextWidth", start)
    assert end != -1, 'אין ב-Mermaid "const longestTextWidth" אחרי legend.append("text") — ציור המקרא השתנה'
    statement = source[start:end]
    assert statement.startswith('legend.append("text").attr("x", LEGEND_RECT_SIZE + LEGEND_SPACING)'), statement
    assert "text-anchor" not in statement and "direction" not in statement, statement

    assert source.count(".legend text {") == 1
    style = source[source.index(".legend text {") :]
    style = style[: style.index("}")]
    assert "text-anchor" not in style and "direction" not in style, style


def test_the_browser_test_uses_the_spacing_mermaid_draws():
    """הטסט בדפדפן משווה את הרווח בין הריבוע לטקסט ל-``LEGEND_SPACING`` שלו — אותו מספר כמו ב-Mermaid."""
    in_mermaid = re.findall(r"const LEGEND_SPACING = (\d+);", _mermaid_source())
    browser_test = (Path(__file__).parent / "test_mermaid_pie_legend_browser.py").read_text(encoding="utf-8")
    in_test = re.findall(r"^LEGEND_SPACING = (\d+)$", browser_test, re.MULTILINE)
    assert len(in_mermaid) == 1 and in_test == in_mermaid, (in_mermaid, in_test)
