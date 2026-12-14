"""האייקונים של חלון התזכורות נבנים בעותק של ``buildStrokeIcon`` — והעותק אינו נסחף מהמקור.

``reminderIcon`` ב-``base.html`` בונה SVG מקווקו בדיוק כמו ``buildStrokeIcon`` במנוע הפתק (``sticky-md-render.js``):
אותו ``viewBox``, אותו עובי קו, אותם קצוות, ``currentColor`` ו-``aria-hidden``. הוא עותק ולא קריאה, כי המנוע נטען
רק בעמודים שיש בהם פתקים, והחלון עולה בכל עמוד (ההערה מעל ``reminderIcon``). עותק שני בלי מנגנון שמגלה סחיפה
הוא R6 — ולכן הבדיקה הזו קוראת את שתי הפונקציות מהמקור ומשווה את התכונות הקבועות שהן מציבות על ה-``svg``.
מי שמשנה אחת מהן בלי השנייה — נופל כאן. ``width`` ו-``height`` מחוץ להשוואה: ``reminderIcon`` מקבל גודל, והמנוע
משאיר אותו ל-CSS של הכפתור.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BASE_TEMPLATE = REPO_ROOT / "webapp" / "templates" / "base.html"
ENGINE = REPO_ROOT / "webapp" / "static" / "js" / "sticky-md-render.js"

_SET_ATTRIBUTE = re.compile(r"svg\.setAttribute\('([\w-]+)',\s*'([^']*)'\)")


def _function_body(source: str, signature: str) -> str:
    """גוף הפונקציה, מהחתימה ועד הסוגר שסוגר אותה — לפי ספירת סוגריים מסולסלים."""
    start = source.index(signature)
    open_at = source.index("{", start)
    depth = 0
    for i in range(open_at, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[open_at:i + 1]
    raise AssertionError(f"לא נמצא סוף לפונקציה {signature}")


def _svg_attributes(source: str, signature: str) -> dict[str, str]:
    assert source.count(signature) == 1, f"החתימה {signature!r} לא נמצאה פעם אחת בדיוק"
    return dict(_SET_ATTRIBUTE.findall(_function_body(source, signature)))


def test_the_reminder_icons_are_built_like_the_engines_icons():
    ours = _svg_attributes(BASE_TEMPLATE.read_text(encoding="utf-8"), "function reminderIcon(shapes, size){")
    engine = _svg_attributes(ENGINE.read_text(encoding="utf-8"), "function buildStrokeIcon(shapes){")
    assert engine, "לא נמצאו תכונות קבועות ב-buildStrokeIcon — הבדיקה הייתה עוברת על כלום"
    assert ours == engine, (ours, engine)
