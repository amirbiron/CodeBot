"""הגופן (Heebo) והאייקונים (Font Awesome) מוגשים מהאתר, ומה שהגיליונות שלהם מבקשים באמת קיים.

**למה.** שני הגיליונות עוצרים את הציור של כל עמוד באתר. עד ינואר 2027 הם הגיעו מ-Google Fonts ומ-cdnjs, ולכן כל עמוד חיכה לשני
אתרים זרים. עכשיו ``scripts/fetch_site_fonts.py`` כותב אותם לריפו, והקובץ הזה שומר על מה שאין עליו שגיאה בשרת: כתובת של גופן
שלא קיים, קובץ שהוחלף בלי שם חדש (הדפדפן שומר אותו לשנה), ותבנית שחזרה ל-CDN.

שהעמוד באמת מוצג איתם, בלי לבקש אותם מאף אתר אחר — ``tests/test_editor_on_demand_browser.py``.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
STATIC = REPO / "webapp" / "static"
TEMPLATES = REPO / "webapp" / "templates"

SHEETS = {"heebo.css": "heebo", "font-awesome.min.css": "font-awesome"}


def _sheet(name: str) -> str:
    return (STATIC / "css" / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(("sheet", "folder"), SHEETS.items())
def test_every_font_the_sheet_asks_for_is_here_under_the_hash_of_its_content(sheet, folder):
    urls = re.findall(r"url\(([^)]+)\)", _sheet(sheet))
    assert urls and all(url.startswith(f"../fonts/{folder}/") for url in urls), urls
    asked = {url.rsplit("/", 1)[1] for url in urls}
    files = {path.name: path for path in (STATIC / "fonts" / folder).iterdir()}
    assert asked == set(files), "גופן חסר, או קובץ שנשאר בלי שאיש מבקש אותו"
    for name, path in files.items():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:8]
        assert name.endswith(f"-{digest}.woff2"), f"{name}: התוכן השתנה והשם לא, והדפדפן ימשיך להגיש את הישן ({digest})"


def test_heebo_covers_the_weights_and_the_scripts_of_the_site():
    faces = re.findall(r"@font-face \{([^}]*)\}", _sheet("heebo.css"))
    assert faces and all("font-family: 'Heebo'" in face and "font-weight: 300 700" in face for face in faces)
    assert all("font-display: swap" in face for face in faces), "הטקסט מוצג מיד בגופן חלופי, ולא מחכה לקובץ"
    ranges = " ".join(re.findall(r"unicode-range: ([^;]+);", _sheet("heebo.css")))
    assert "U+0590-05FF" in ranges and "U+0000-00FF" in ranges, "עברית ולטינית"


def test_font_awesome_is_whole():
    """אותה גרסה, עם כל האייקונים ועם השמות של הגרסאות הקודמות (``fa fa-...``)."""
    css = _sheet("font-awesome.min.css")
    assert "Font Awesome Free 6.4.0" in css[:200]
    assert len(set(re.findall(r"\.fa-[a-z0-9-]+:before", css))) > 2400
    families = set(re.findall(r'@font-face\{font-family:"?([^";]+)', css))
    assert families == {
        "Font Awesome 6 Brands", "Font Awesome 6 Free", "Font Awesome 5 Brands", "Font Awesome 5 Free", "FontAwesome"
    }


def test_no_template_asks_another_site_for_them():
    away = [
        str(path.relative_to(REPO)) for path in TEMPLATES.rglob("*.html")
        if re.search(r"https://[^\"'\s]*(family=Heebo|font-?awesome)", path.read_text(encoding="utf-8"), re.IGNORECASE)
    ]
    assert away == []


def test_the_page_recognises_the_icons_by_the_address_of_the_sheet():
    """``base.html`` מחפש את הגיליון לפי הכתובת, וכשהוא לא מוצא — מסתיר את כל האייקונים (``no-fa-icons``)."""
    base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    link = re.search(r"filename='(css/font-awesome[^']*)'", base)
    probes = re.findall(r'link\[href\*="([^"]+)"\]', base)
    assert link and probes and any(probe in link.group(1) for probe in probes), (link, probes)
