#!/usr/bin/env python3
"""האם קובץ הייצוא של אתר התיעוד ייכנס לוובאפ — נבדק בבנייה, לפני המיזוג.

**למה.** הוובאפ מסרב לקובץ גדול מ-``EXPORT_MAX_BYTES`` (``services/docs_search_contract.py``), ואז אינדקס החיפוש
בתיעוד נשאר על הפריסה הקודמת. ב-2.1.2027 הקובץ עבר את התקרה ב-20,497 בתים: ה-CI של ה-PR היה ירוק, והבעיה התגלתה
רק אחרי המיזוג, בהתראה של ``scripts/docs_index_check.py``. התיעוד גדל בכל PR, ולכן כל PR יכול להיות זה שעובר.

**מה קורה ב-``documentation.yml``:** ב-PR חריגה מכשילה את הבנייה. ב-``main`` האתר נפרס בכל זאת, כי הוא עצמו תקין,
נשלחת התראה לטלגרם, והבדיקה שמחכה לאינדקס (``check-docs-index``) לא רצה: היא הייתה שולחת שוב ושוב את אותו קובץ.

**למה ההחלטה כאן ולא לפי הקוד שהוובאפ החזיר** (``export_too_large``): מיזוג פורס גם את האתר וגם את הוובאפ. כשה-PR
מעלה את התקרה, הוובאפ הקודם עוד יכול לסרב לקובץ שהבא אחריו יקבל, ושם הניסיון החוזר הוא מה שמתקן. הבנייה יודעת את
שניהם, הגודל והתקרה, מאותו קומיט.

**הסיום.** 0 — הקובץ נכנס; מעל :data:`WARN_SHARE` מהתקרה נכתבת גם אזהרה. 1 — הוא גדול מדי. 2 — אין קובץ. בשני
הכשלים ההודעה נכתבת ל-``$GITHUB_OUTPUT`` בשם ``message``, והצעד שאחרי הבדיקה שולח אותה לטלגרם.

**הרצה מקומית:** ``python scripts/docs_export_size_check.py docs/_build/html``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# הסקריפט רץ לבדו, ואז ``sys.path[0]`` הוא ``scripts/``. המודול שמיובא טהור, כמו ב-``scripts/docs_index_check.py``.
sys.path.insert(0, str(ROOT))

from services.docs_search_contract import EXPORT_MAX_BYTES, EXPORT_PATH  # noqa: E402

#: מאיזה חלק של התקרה מזהירים. בקצב של סוף 2026, כ-28 אלף בתים ביום, זה יותר מחודש לפני שהבנייה נכשלת.
WARN_SHARE = 0.9

HOW_TO_RAISE = (
    "מעלים את EXPORT_MAX_BYTES ב-services/docs_search_contract.py, אחרי מדידה של הזיכרון "
    "ב-scripts/measure_docs_index_memory.py"
)


def verdict(size: int, limit: int = EXPORT_MAX_BYTES) -> tuple[str, str]:
    """``(level, text)``: ``ok``, ``warning`` או ``error``, והמשפט שמסביר. הטקסט נכנס לפקודות של GitHub ולכן הוא
    שורה אחת, בלי סימן אחוז (שם הוא תו של קידוד)."""
    measured = f"קובץ הייצוא של התיעוד הוא {size:,} בתים, והתקרה של הוובאפ היא {limit:,}"
    if size > limit:
        return "error", f"{measured}. הוא גדול מדי ב-{size - limit:,} בתים, והחיפוש בתיעוד לא יתעדכן ממנו. {HOW_TO_RAISE}."
    if size > WARN_SHARE * limit:
        return "warning", f"{measured}. נשארו {limit - size:,} בתים, ומעבר להם הבנייה תיכשל. {HOW_TO_RAISE}."
    return "ok", f"{measured}. נשארו {limit - size:,} בתים."


def _append(variable: str, text: str) -> None:
    """שורה לקובץ שמשתנה הסביבה ``variable`` מצביע אליו, כשהסקריפט רץ ב-GitHub Actions."""
    path = os.environ.get(variable)
    if path:
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(text + "\n")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    export = Path(argv[0]) / EXPORT_PATH
    if not export.is_file():
        text = f"הייצוא הצליח, אבל אין קובץ ב-{export}."
        print(text, file=sys.stderr)
        _append("GITHUB_OUTPUT", f"message={text}")
        return 2
    level, text = verdict(export.stat().st_size)
    print(text)
    if level != "ok":
        print(f"::{level} title=Docs export size::{text}")
        _append("GITHUB_STEP_SUMMARY", f"⚠️ {text}")
    if level == "error":
        _append("GITHUB_OUTPUT", f"message={text}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
