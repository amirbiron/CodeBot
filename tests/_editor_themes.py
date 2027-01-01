"""שתי הערכות של העורך הציבורי (``/markdown-editor``) לבדיקות, במקום הערכות שבמסד.

**למה קובץ משותף.** כמעט כל בדיקה של העמוד מחליפה את ``_get_shared_theme_cached``, וכל אחת החזיקה עותק משלה של אותה ערכה מדומה.
מאז שלעמוד יש ערכה כהה ובהירה, עותק שמכיר רק אחת מהן מריץ את העמוד במצב שלא קורה בפרודקשן: בלי הכפתור, ובלי הסקריפט שבוחר.

**והדפדפן חייב ``color_scheme``.** הערכה נבחרת לפי המכשיר, ו-Chromium של Playwright במצב בהיר כברירת מחדל. בדיקה שאינה על הערכה
פותחת הקשר עם ``color_scheme="dark"``, כי הצבעים שהיא מודדת נכתבו מול הערכה הכהה.

הצבעים אינם אלה של הפרודקשן: לכל משתנה ערך שונה בשתי הערכות, כדי שבדיקה תבחין ביניהן.
"""

from __future__ import annotations

import copy

#: המבנה ש-``_shared_theme_from_doc`` ב-``webapp/app.py`` מחזיר. ``colors`` לא ריק: ערכה בלי צבעים נחשבת חסרה.
DARK_THEME = {
    "id": "everforest_dark",
    "name": "Everforest Dark",
    "description": "",
    "colors": {
        "--bg-primary": "#2d353b",
        "--bg-secondary": "#343f44",
        "--bg-tertiary": "#3d484d",
        "--text-primary": "#d3c6aa",
        "--text-secondary": "#9da9a0",
        "--card-border": "#475258",
    },
    "syntax_css": ':root[data-theme-type="custom"] .tok-heading { color: #7fbbb3 !important; }',
    "syntax_colors": {"heading": "#7fbbb3"},
    "is_featured": False,
}

LIGHT_THEME = {
    "id": "pen_paper_coffee_ui",
    "name": "Pen Paper Coffee UI",
    "description": "",
    "colors": {
        "--bg-primary": "#f8f6f1",
        "--bg-secondary": "#ebe8df",
        "--bg-tertiary": "#e0dad3",
        "--text-primary": "#2b3f6a",
        "--text-secondary": "#616161",
        "--card-border": "#d4d4d4",
    },
    "syntax_css": ':root[data-theme-type="custom"] .tok-heading { color: #6e4e44 !important; }',
    "syntax_colors": {"heading": "#6e4e44"},
    "is_featured": False,
}

EDITOR_THEMES = (DARK_THEME, LIGHT_THEME)


def editor_theme_store(*themes):
    """תחליף ל-``_get_shared_theme_cached``: מכיר רק את ``themes``, ומחזיר עותק, כמו המקור. כל מזהה אחר — ``None``."""
    known = {theme["id"]: theme for theme in themes}
    return lambda theme_id: copy.deepcopy(known.get(theme_id))


#: שתי הערכות זמינות — המצב של הפרודקשן.
fake_editor_theme = editor_theme_store(*EDITOR_THEMES)
