"""העורך הציבורי (``/markdown-editor``): עורך Markdown ותצוגה חיה, בלי התחברות, לגולשים שמגיעים מחיפוש.

כאן רק הנתונים שהעמוד נשען עליהם; הראוט הוא ``markdown_editor`` ב-``webapp/app.py``, והתבנית
``webapp/templates/markdown_editor.html``.

- **טקסט ההדגמה** — ``markdown_editor_demo.md`` שליד הקובץ הזה. העורך מציג אותו בכניסה הראשונה, ו"טען דוגמה"
  מחזיר אותו. הוא עותק של המסמך ``CodeKeeper_Markdown.md`` ב-CodeKeeper, בלי הכותרות H5 ו-H6 (התצוגה החיה לא
  מרנדרת אותן — ``DOCUMENT_MAX_LEVEL`` ב-``md-heading-level-plugin.js``), והעותק כאן הוא מה שהעמוד מציג: שינוי במסמך שם
  אינו מגיע לעמוד בלי עדכון של הקובץ כאן.
- **הערכה** — :data:`THEME_ID` הכהה ו-:data:`LIGHT_THEME_ID` הבהירה הם ה-slugs של שתי ערכות ציבוריות ב-``shared_themes``.
  העמוד מוצג באחת מהן לכל גולש, מחובר או לא, בלי קשר לערכה שבחר לשאר האתר: בכניסה לפי המכשיר שלו, ואחרי לחיצה על הכפתור
  העגול — לפי הבחירה.
- **הייצוא ל-HTML מעוצב** — :data:`EXPORT_THEME_IDS` הן הערכות שאפשר לייצא בהן (מתוך ``EXPORT_PRESETS``),
  ו-:func:`katex_inline_css` הוא ה-CSS של KaTeX שנכנס לקובץ כשבמסמך יש נוסחה. השרת מגיש רק את השלד, בלי
  הטקסט — ההסבר בראש החלק על השלד ב-``services/styled_export_service.py``.
- **הקישור הציבורי** ("צור קישור") — המגבלות שלו כאן (:data:`PUBLIC_SHARE_RATE_LIMIT`, :data:`PUBLIC_SHARE_DAILY_LIMIT`,
  :data:`PUBLIC_SHARE_MAX_BODY_BYTES`); הראוטים ``markdown_editor_create_share`` ו-``markdown_editor_delete_share``
  ב-``webapp/app.py``, והמסמך ב-``styled_shares.py``. זו הפעולה היחידה בעמוד ששומרת את הטקסט בשרת, ורק בלחיצה.
- **"תעשה סדר"** — ``services/editor_tidy_service.py``, והמכסות ב-``services/editor_ai_quota.py``. גם הוא שולח את הטקסט רק
  בלחיצה, והטקסט לא נשמר.

התיעוד: ``docs/webapp/markdown-editor.rst``.
"""

from __future__ import annotations

import base64
import re
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from services.styled_export_service import EXPORT_PRESETS, export_mermaid_theme
from styled_shares import STYLED_SHARE_MAX_MARKDOWN_BYTES

#: הערכות הציבוריות (``shared_themes``) שהעמוד מוצג בהן: הכהה, והבהירה. שתיהן נשלחות לדפדפן, והוא מדליק אחת — השרת לא יודע
#: אם המכשיר כהה. slug שאין לו ערכה פעילה אינו שגיאה: נרשמת אזהרה, והעמוד מוצג בשנייה, בלי הכפתור (``markdown_editor``
#: ב-``webapp/app.py``). הצבעים עצמם בערכה שפורסמה, ולא כאן.
THEME_ID = "everforest_dark"
LIGHT_THEME_ID = "pen_paper_coffee_ui"

DEMO_PATH = Path(__file__).with_name("markdown_editor_demo.md")

#: הערכות שאפשר לייצא בהן מהעורך, לפי הסדר שבו הן מוצגות. כל ערך אחר בנתיב השלד מקבל 404.
EXPORT_THEME_IDS: tuple[str, ...] = ("morass", "pen-paper-coffee", "everforest-dark")

# --- הקישור הציבורי ("צור קישור") ------------------------------------------------------------------------------
# הקישור קבוע — אין לו תוקף, והוא נשאר עד שהגולש מוחק אותו במפתח המחיקה, או שאדמין מוחק אותו. לכן המגבלות שכאן
# מגבילות את **קצב** הגידול של המסד, ולא את הגודל הכולל: קישורים שלא נמחקים מצטברים בלי סוף. ההחלטה עליהן — קבוע, ובלי
# תקרה מצטברת — היא של בעל הפרויקט (8.11.2026). התקרה על הטקסט היא זו של כל קישור מהצורה השנייה,
# ``STYLED_SHARE_MAX_MARKDOWN_BYTES`` ב-``styled_shares.py``, והמדידה שהיא נשענת עליה כתובה שם.

#: המגבלה לכל גולש, במחרוזת של Flask-Limiter (``limits`` 5.6.0 מפריד כמה מגבלות ב-``;``). המפתח הוא ``_client_rate_key``
#: ב-``webapp/app.py``, שלגולש לא מחובר לוקח את הכתובת השמאלית ב-``X-Forwarded-For`` — כתובת שהגולש שולט בה, ולכן
#: אפשר לעקוף את המגבלה הזו (הפתק "K2: מגבלת הקצב לפי IP עקיפה" בלוח issues ב-CodeKeeper). מה שבכל זאת מגביל את קצב
#: הגידול הוא :data:`PUBLIC_SHARE_DAILY_LIMIT`, שאינו תלוי בכתובת.
PUBLIC_SHARE_RATE_LIMIT = "3 per hour;9 per day"

#: התקרה הכוללת: כמה קישורים מהעורך, בכל האתר יחד, נוצרו ב-:data:`PUBLIC_SHARE_DAILY_WINDOW` האחרון **ועדיין קיימים**.
#: הספירה היא על המסמכים במסד (אינדקס ``STYLED_SHARE_PUBLIC_EDITOR_RECENT_INDEX_NAME``), ולכן אינה תלויה בכתובת ה-IP,
#: בתהליך או ב-Redis — וקישור שנמחק כבר לא נספר: היא מגבילה כמה המסד גדל בחלון, וקישור שנמחק כבר לא תופס בו מקום. מי
#: שיוצר ומוחק שוב ושוב עובר אותה בלי שהמסד גדל, ואת הקצב שלו מגבילות רק המגבלה לכל גולש (``PUBLIC_SHARE_RATE_LIMIT``)
#: והמגבלה הגורפת על המחיקה — שתיהן לפי IP, ולכן עקיפות עד שהבאג בפתק K2 יתוקן.
#: ספירה ואחריה כתיבה אינן פעולה אחת, ולכן בקשות שמגיעות יחד ממש בקצה יכולות לעבור אותה במעט — תקרה רכה, לא מנעול.
PUBLIC_SHARE_DAILY_LIMIT = 30
PUBLIC_SHARE_DAILY_WINDOW = timedelta(hours=24)

#: התקרה על גוף הבקשה, לפני שהוא נקרא. הדפדפן שולח ``JSON.stringify`` של הטקסט, ושם תו בקרה (בית אחד ב-UTF-8) נכתב
#: ``\u0001`` — שישה בתים, היחס הגבוה ביותר; גרשיים, לוכסן הפוך ושורה חדשה — פי שניים; עברית ואמוג'י — כמו שהם
#: (נמדד ב-8.11.2026 ב-Node 22, אותו מנוע V8 של Chromium). לכן טקסט בתקרה נכנס תמיד בפי שישה, ועוד מקום למפתחות
#: ולמזהה הערכה. הגוף הוא שכבה נפרדת מהתקרה על הטקסט, שנמדדת אחרי הפענוח, בבתים של UTF-8.
PUBLIC_SHARE_MAX_BODY_BYTES = 6 * STYLED_SHARE_MAX_MARKDOWN_BYTES + 1024

#: ה-CSS של התצוגה, שבתוכו ה-CSS של KaTeX. esbuild (``webapp/static_build/build-md-preview.mjs``) כותב לפני כל
#: קובץ מקור הערה עם הנתיב שלו, והקטע של KaTeX הוא מההערה שלו ועד ההערה של הקובץ הבא.
MD_PREVIEW_BUNDLE_CSS = Path(__file__).with_name("static") / "css" / "md_preview.bundle.css"
KATEX_CSS_START = "/* node_modules/katex/dist/katex.min.css */"
KATEX_CSS_END = "/* webapp/static_build/md-preview-style.css */"

# הצהרת ``src`` של גופן בקטע של KaTeX, ובתוכה רשומות ``url("./fonts/<שם>") format("<סוג>")``. כל הצהרה נבנית מחדש
# בשלמותה מרשומת ה-woff2 שלה — כל דפדפן שתומך ב-KaTeX קורא אותו — ולכן הסדר של הרשומות, וה-woff וה-ttf שלצדה, לא
# משנים את מה שיוצא.
_KATEX_FONT_SRC_DECL_RE = re.compile(r"src:\s*(?P<entries>[^;]+);")
_KATEX_FONT_ENTRY_RE = re.compile(r'url\("\./fonts/(?P<name>[^"]+)"\)\s*format\("(?P<format>[^"]+)"\)')


def export_themes() -> list[dict]:
    """הערכות של הייצוא, לבורר בעמוד: מזהה, שם, וערכת ה-Mermaid לפי בהירות הערכה."""
    themes = []
    for theme_id in EXPORT_THEME_IDS:
        preset = EXPORT_PRESETS[theme_id]
        themes.append({
            "id": theme_id,
            "name": preset["name"],
            "description": preset.get("description", ""),
            # ``default`` היא הערכה הבהירה של Mermaid, ו-``dark`` הכהה — הכרעה אחת עם חלון הייצוא של המחוברים
            "mermaid_theme": export_mermaid_theme(preset),
            "bg": preset["variables"]["--bg-primary"],
            "accent": preset["variables"]["--primary"],
        })
    return themes


@lru_cache(maxsize=1)
def katex_inline_css() -> str:
    """ה-CSS של KaTeX מתוך הבאנדל של התצוגה, עם גופני woff2 בתוכו (base64), לקובץ שנפתח בלי רשת.

    נקרא בבקשה הראשונה שצריכה אותו ונשמר בזיכרון של התהליך. כשל — סימון שחסר בבאנדל, או גופן שחסר
    בתיקייה — **זורק**, ולא מחזיר CSS חלקי: נוסחה בלי ה-CSS שלה מותחת את כל העמוד לרוחב (השורש הריבועי של
    KaTeX 0.16.25 מצויר ב-SVG ברוחב ``400em``; על טקסט ההדגמה העמוד נמתח ל-6,670px, נמדד ב-Chromium ב-5.11.2026).
    ``lru_cache`` לא שומר חריגה, ולכן הבקשה הבאה תנסה שוב. ``tests/test_markdown_editor_export.py`` בודק שכל גופן
    נכנס, ושגופן חסר זורק.
    """
    bundle = MD_PREVIEW_BUNDLE_CSS.read_text(encoding="utf-8")
    start = bundle.index(KATEX_CSS_START)
    end = bundle.index(KATEX_CSS_END, start)
    fonts_dir = MD_PREVIEW_BUNDLE_CSS.parent / "fonts"

    def embed(match: re.Match) -> str:
        woff2 = [m.group("name") for m in _KATEX_FONT_ENTRY_RE.finditer(match.group("entries")) if m.group("format") == "woff2"]
        if len(woff2) != 1:
            raise ValueError(f"katex_inline_css: בהצהרת src יש {len(woff2)} גופני woff2 במקום אחד: {match.group(0)[:200]}")
        data = (fonts_dir / woff2[0]).read_bytes()
        return f'src: url(data:font/woff2;base64,{base64.b64encode(data).decode("ascii")}) format("woff2");'

    css = _KATEX_FONT_SRC_DECL_RE.sub(embed, bundle[start:end])
    if "./fonts/" in css:
        raise ValueError("katex_inline_css: נשארה הפניה לגופן בקובץ חיצוני")
    return css


#: הפלטה של highlight.js שנגזרת ממשתני הערכה, והכללים שמחברים אליה את מחלקות highlight.js — מתוך הצבעים של
#: התצוגה, בין הסימונים שבקובץ (הבלוק של ערכה מותאמת או משותפת, ואחריו כללי ``#md-content .hljs-*``).
MD_CONTENT_COLORS_CSS = Path(__file__).with_name("static") / "css" / "md-content-colors.css"
EXPORT_HLJS_PALETTE_START = "/* export-hljs-palette:start"
EXPORT_HLJS_PALETTE_END = "/* export-hljs-palette:end */"
EXPORT_HLJS_RULES_START = "/* export-hljs-rules:start"
EXPORT_HLJS_RULES_END = "/* export-hljs-rules:end */"
#: הבורר שהכללים נכתבים תחתיו בקובץ המיוצא, במקום ``#md-content``: המיכל של התוכן ב-``export/styled_document.html``.
EXPORT_HLJS_FALLBACK_ROOT = "main.container"


def _between(text: str, start: str, end: str) -> str:
    """הטקסט שבין סוף שורת הסימון ``start`` ל-``end`` — וזורק כשאחד מהם חסר."""
    begin = text.index(start)
    begin = text.index("*/", begin) + 2
    return text[begin:text.index(end, begin)]


@lru_cache(maxsize=1)
def export_hljs_fallback_css() -> str:
    """צבעי highlight.js לייצוא בערכה שאין לה צבעים משלה (``hljs_fallback`` של ``get_export_theme``).

    זו אותה פלטה שהתצוגה צובעת בה ערכה מותאמת או משותפת — מילת מפתח ב-``--primary``, מחרוזת ב-``--success``, הערה
    ב-``--text-muted`` וכו' — והיא נקראת מ-``md-content-colors.css`` ולא נכתבת כאן שוב, כדי שלא יהיו שני עותקים
    שנסחפים. ``#md-content`` מוחלף ב-``EXPORT_HLJS_FALLBACK_ROOT``.

    נקרא בבקשה הראשונה ונשמר בזיכרון של התהליך. סימון שחסר **זורק**, כמו ``katex_inline_css``; ``lru_cache`` לא
    שומר חריגה, ולכן הבקשה הבאה תנסה שוב.
    """
    css = MD_CONTENT_COLORS_CSS.read_text(encoding="utf-8")
    palette = _between(css, EXPORT_HLJS_PALETTE_START, EXPORT_HLJS_PALETTE_END).strip()
    rules = _between(css, EXPORT_HLJS_RULES_START, EXPORT_HLJS_RULES_END).strip()
    if "--hljs-keyword" not in palette or "#md-content .hljs-keyword" not in rules:
        raise ValueError("export_hljs_fallback_css: הסימונים ב-md-content-colors.css כבר לא סוגרים את הפלטה והכללים")
    root = EXPORT_HLJS_FALLBACK_ROOT
    return f"{root} {{\n{palette}\n}}\n{rules.replace('#md-content', root)}\n"


@lru_cache(maxsize=1)
def demo_text() -> str:
    """טקסט ההדגמה, כפי שהוא בקובץ.

    נקרא בבקשה הראשונה ולא בזמן ייבוא, ונשמר בזיכרון של התהליך. ``lru_cache`` שומר רק ערך שהוחזר:
    קריאה שזרקה (קובץ חסר) תנסה שוב בבקשה הבאה, ולא תיזכר ככישלון.
    """
    return DEMO_PATH.read_text(encoding="utf-8")
