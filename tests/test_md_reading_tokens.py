"""עמודת הקריאה: הערכים במקום אחד (``md-reading-tokens.css``), וכל מי שקורא אותם טוען אותו.

**מה ההחלטה.** מצב הקריאה (``reader.css``) ותצוגת המסמך (``md_preview.html`` עם ``md-content-layout.css``, שמשותף גם
לתצוגה החיה) מציגים את אותו מסמך. רוחב הנייר, הריווח בין השורות והריפוד של קוד בשורה נקבעו עד דצמבר 2026 בכל
אחד מהם בנפרד, והם נסחפו: מצב הקריאה הציג עמודה ממוסגרת בריווח מרווח, ותצוגת המסמך נמתחה מקצה לקצה בריווח הצפוף
של הדפדפן, וקופסאות של קוד בשורה בשתי שורות סמוכות עלו שם זו על זו. היום הערכים יושבים ב-``md-reading-tokens.css``,
והצרכנים קוראים אותם ב-``var()``.

**למה בדיקת מקור, ולא רק דפדפן.** ``tests/test_md_reading_column_browser.py`` מודד את ההתנהגות, אבל ב-CI אין
Chromium בריצת הטסטים, והוא מדולג שם. ושני הכשלים שהקובץ הזה תופס שקטים לגמרי בדפדפן: תבנית שטוענת את
``md-content-layout.css`` בלי הקובץ של הערכים מקבלת ``var()`` שאינו נפתר, והתכונה פשוט מתנהגת כאילו לא נכתבה —
בלי שגיאה ובלי אזהרה; וערך שהוקלד חזרה באחד הצרכנים נראה נכון עד היום שמשנים את הקובץ המשותף.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "webapp" / "templates"
CSS = REPO / "webapp" / "static" / "css"
TOKENS = CSS / "md-reading-tokens.css"

#: הטוקנים שהקובץ המשותף מצהיר עליהם.
TOKEN_NAMES = (
    "--md-reading-column-max",
    "--md-reading-line-height",
    "--md-inline-code-pad-block",
    "--md-inline-code-pad-inline",
)

#: הקבצים שקוראים את הטוקנים. תבנית שטוענת אחד מהם חייבת לטעון את ``md-reading-tokens.css`` לפניו.
CONSUMERS = ("css/md-content-layout.css", "css/reader.css")

_LINK = re.compile(r"""<link\b[^>]*\bhref\s*=\s*"[^"]*filename\s*=\s*['"]([^'"]+)['"][^>]*>""", re.S)
_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def _declarations(css: str, selector: str) -> dict[str, str]:
    """ההצהרות של הכלל שרשימת הבוררים שלו היא בדיוק ``selector`` (רווחים מנורמלים). כלל חסר — כישלון, לא מילון ריק."""
    text = _COMMENT.sub("", css)
    want = " ".join(selector.split())
    for sel, body in _RULE.findall(text):
        if " ".join(sel.split()) == want:
            out = {}
            for decl in body.split(";"):
                if ":" in decl:
                    name, value = decl.split(":", 1)
                    out[name.strip()] = " ".join(value.split())
            return out
    raise AssertionError(f"לא נמצא כלל עם הבורר {selector!r}")


def _style_block(template: Path) -> str:
    """ה-``<style>`` הראשון בתבנית — שם יושבים הכללים של העמוד."""
    match = re.search(r"<style>(.*?)</style>", template.read_text(encoding="utf-8"), re.S)
    assert match, f"לא נמצא <style> ב-{template.name}"
    return match.group(1)


def test_the_tokens_file_declares_every_token_on_root():
    rule = _declarations(TOKENS.read_text(encoding="utf-8"), ":root")
    missing = [name for name in TOKEN_NAMES if not rule.get(name)]
    assert not missing, f"md-reading-tokens.css אינו מצהיר על: {missing}"


def test_every_template_that_loads_a_consumer_loads_the_tokens_before_it():
    """כולל partials: ``_live_preview_styles.html`` הוא מה שעמודי העריכה וההעלאה והעורך הציבורי טוענים."""
    checked = []
    problems = []
    for path in sorted(TEMPLATES.rglob("*.html")):
        assets = _LINK.findall(path.read_text(encoding="utf-8"))
        for consumer in CONSUMERS:
            if consumer not in assets:
                continue
            checked.append((path.name, consumer))
            if "css/md-reading-tokens.css" not in assets:
                problems.append(f"{path.name}: טוען את {consumer} בלי md-reading-tokens.css")
            elif assets.index("css/md-reading-tokens.css") > assets.index(consumer):
                problems.append(f"{path.name}: md-reading-tokens.css נטען אחרי {consumer}")
    # תנאי מקדים: בלי אף טוען הבדיקה עוברת על כלום — למשל אם צורת התגית השתנתה והביטוי כבר לא תופס אותה.
    loaders = {name for name, _ in checked}
    assert {"md_preview.html", "_live_preview_styles.html", "reader_mode.html"} <= loaders, checked
    assert not problems, "\n".join(problems)


def test_the_consumers_read_the_tokens_and_hold_no_copy_of_their_own():
    """כל ערך נקרא דרך ``var()`` של הטוקן — מספר שהוקלד במקומו הוא עותק שני, שלא יזוז כשהקובץ המשותף ישתנה."""
    layout = (CSS / "md-content-layout.css").read_text(encoding="utf-8")
    reader = (CSS / "reader.css").read_text(encoding="utf-8")
    preview = _style_block(TEMPLATES / "md_preview.html")
    pad = "var(--md-inline-code-pad-block) var(--md-inline-code-pad-inline)"
    expected = [
        ("md-content-layout.css", layout, "#md-content", "line-height", "var(--md-reading-line-height)"),
        ("md-content-layout.css", layout, "#md-content code:not(pre code)", "padding", pad),
        ("reader.css", reader, "body.reader-mode", "line-height", "var(--md-reading-line-height)"),
        ("reader.css", reader, ".reader-container", "max-width", "var(--md-reading-column-max)"),
        ("reader.css", reader, ".reader-content code:not(pre code)", "padding", pad),
    ]
    wrong = []
    for name, css, selector, prop, value in expected:
        got = _declarations(css, selector).get(prop)
        if got != value:
            wrong.append(f"{name} {selector} {{ {prop}: {got} }} — צפוי {value}")
    # העמודה של תצוגת המסמך: הכלל הראשון של ``#md-content`` בבלוק של העמוד (הכרטיס).
    column = _declarations(preview, "#md-content")
    if column.get("max-width") != "var(--md-reading-column-max)":
        wrong.append(f"md_preview.html #md-content {{ max-width: {column.get('max-width')} }}")
    assert not wrong, "\n".join(wrong)


def test_the_document_paper_has_no_inline_style():
    """``style`` על ``#md-content`` גובר על כל כלל בגיליון, ולכן שוליים או רוחב שם היו מבטלים בשקט את המירכוז של
    העמודה. עד דצמבר 2026 ישבו שם ``margin-inline`` ו-``width``; הם עברו לכלל של ``#md-content`` ב-``<style>``."""
    page = (TEMPLATES / "md_preview.html").read_text(encoding="utf-8")
    tags = re.findall(r"<div\b[^>]*\bid=\"md-content\"[^>]*>", page)
    assert len(tags) == 1, tags
    assert "style=" not in tags[0], tags[0]
