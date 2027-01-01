#!/usr/bin/env python3
"""מביא לריפו את הגופן של האתר (Heebo) ואת האייקונים (Font Awesome), כדי שיוגשו מהאתר ולא מ-CDN.

הרצה: ``python3 scripts/fetch_site_fonts.py``. כותב את ``webapp/static/css/heebo.css``, את ``webapp/static/css/font-awesome.min.css`` ואת קובצי הגופן שהם מפנים אליהם, תחת ``webapp/static/fonts/``. מריצים רק כשרוצים לעדכן גרסה: ל-Font Awesome — משנים כאן את ``FONT_AWESOME_VERSION``; ל-Heebo — Google Fonts מגיש תמיד את הגרסה האחרונה.

- **hash של התוכן בשם של כל קובץ גופן**, כמו ב-``webapp/static/fonts/about/``: הכתובת שלו כתובה בתוך CSS, בלי ``?v=``, והדפדפן שומר אותו לשנה.
- **``woff2`` בלבד.** ב-Font Awesome יש לצד כל קובץ גם ``ttf``, לדפדפנים שלא מכירים ``woff2``. האתר לא רץ בהם ממילא, כי העורך הוא מודול ES, ולכן ההפניה יורדת.
- **Heebo כטווח משקלים** (``300..700``), ולא חמישה משקלים נפרדים: זה גופן משתנה, קובץ אחד לכל תת-קבוצה של תווים, ובטווח כל קובץ מוצהר פעם אחת.

מה שנכתב נבדק ב-``tests/test_site_fonts.py``, בלי רשת.
"""

from __future__ import annotations

import hashlib
import re
import urllib.request
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "webapp" / "static"

HEEBO_CSS = "https://fonts.googleapis.com/css2?family=Heebo:wght@300..700&display=swap"
FONT_AWESOME_VERSION = "6.4.0"
FONT_AWESOME = f"https://cdnjs.cloudflare.com/ajax/libs/font-awesome/{FONT_AWESOME_VERSION}"

#: Google Fonts בוחר את הפורמט לפי הדפדפן; בלי דפדפן מוכר הוא מגיש ``ttf`` אחד לכל התווים.
BROWSER = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"

HEEBO_HEADER = """/* Heebo, הגופן של האתר. נכתב על ידי scripts/fetch_site_fonts.py; לא לערוך ביד.
 * Copyright 2014 The Heebo Project Authors (https://github.com/OdedEzer/heebo). SIL Open Font License 1.1, https://openfontlicense.org
 */
"""


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": BROWSER}), timeout=60) as response:
        return response.read()


def save_fonts(folder: str, fonts: dict[str, bytes]) -> dict[str, str]:
    """שומר כל גופן ב-``fonts/<folder>/<שם>-<hash>.woff2``, ומחזיר כתובת יחסית ל-CSS לכל שם."""
    target = STATIC / "fonts" / folder
    target.mkdir(parents=True, exist_ok=True)
    names = {name: f"{name}-{hashlib.sha256(data).hexdigest()[:8]}.woff2" for name, data in fonts.items()}
    for name, data in fonts.items():
        (target / names[name]).write_bytes(data)
    return {name: f"../fonts/{folder}/{file}" for name, file in names.items()}


def publish_sheet(name: str, css: str, folder: str) -> None:
    """מחליף את הגיליון, ורק אחר כך מוחק את הגופנים שהוא כבר לא מבקש.

    הסדר הוא מה ששומר על האתר כשהריצה נעצרת באמצע: בכל רגע הגיליון שבדיסק מבקש רק קבצים שקיימים. ההחלפה בשינוי שם של
    קובץ שלם, כדי שגם כתיבה שנקטעה לא תשאיר חצי גיליון."""
    sheet = STATIC / "css" / name
    draft = sheet.with_name(f"{name}.tmp")
    draft.write_text(css, encoding="utf-8")
    draft.replace(sheet)
    for font in (STATIC / "fonts" / folder).glob("*.woff2"):
        if f"/{font.name})" not in css:
            font.unlink()


def heebo() -> None:
    css = fetch(HEEBO_CSS).decode("utf-8")
    faces = re.findall(r"/\* ([\w-]+) \*/\s*@font-face \{[^}]*?url\((https://[^)]+\.woff2)\)", css)
    if not faces or len(faces) != css.count("@font-face"):
        raise SystemExit("התשובה של Google Fonts לא בצורה המוכרת: כל @font-face עם שם של תת-קבוצה ועם woff2")
    urls = save_fonts("heebo", {f"heebo-{subset}": fetch(url) for subset, url in faces})
    for subset, url in faces:
        css = css.replace(url, urls[f"heebo-{subset}"])
    publish_sheet("heebo.css", HEEBO_HEADER + css, "heebo")


def font_awesome() -> None:
    css = fetch(f"{FONT_AWESOME}/css/all.min.css").decode("utf-8")
    css, dropped = re.subn(r',url\([^)]+\.ttf\) format\("truetype"\)', "", css)
    names = sorted(set(re.findall(r"url\(\.\./webfonts/([\w-]+)\.woff2\)", css)))
    if not names or dropped != css.count("@font-face"):
        raise SystemExit("הגיליון של Font Awesome לא בצורה המוכרת: כל @font-face עם woff2 ואחריו ttf")
    urls = save_fonts("font-awesome", {name: fetch(f"{FONT_AWESOME}/webfonts/{name}.woff2") for name in names})
    for name, url in urls.items():
        css = css.replace(f"../webfonts/{name}.woff2", url)
    publish_sheet("font-awesome.min.css", css, "font-awesome")


if __name__ == "__main__":
    heebo()
    font_awesome()
