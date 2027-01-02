"""הגופן (Heebo), כתב היד של עמוד הבית (Gveret Levin) והאייקונים (Font Awesome) מוגשים מהאתר, ומה שהגיליונות שלהם מבקשים באמת קיים.

**למה.** שני הגיליונות עוצרים את הציור של כל עמוד באתר. עד ינואר 2027 הם הגיעו מ-Google Fonts ומ-cdnjs, ולכן כל עמוד חיכה לשני
אתרים זרים. עכשיו ``scripts/fetch_site_fonts.py`` כותב אותם לריפו, והקובץ הזה שומר על מה שאין עליו שגיאה בשרת: כתובת של גופן
שלא קיים, קובץ שהוחלף בלי שם חדש (הדפדפן שומר אותו לשנה), ותבנית שחזרה ל-CDN.

שהעמוד באמת מוצג איתם, בלי לבקש אותם מאף אתר אחר — ``tests/test_editor_on_demand_browser.py``.
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
STATIC = REPO / "webapp" / "static"
TEMPLATES = REPO / "webapp" / "templates"

sys.path.insert(0, str(REPO))

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _css_rules import css_rules, template_css  # noqa: E402
from scripts import fetch_site_fonts as script  # noqa: E402  (אחרי sys.path.insert, כמו בשאר טסטי הריפו)

SHEETS = {"heebo.css": "heebo", "gveret-levin.css": "gveret-levin", "font-awesome.min.css": "font-awesome"}
PRELOAD = "_gveret_levin_preload.html"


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


def test_the_handwriting_covers_hebrew_and_english_and_is_preloaded():
    """עמוד הבית מלא באנגלית, ולכן לא הגופן החתוך של עמוד האודות (``fonts/about/``). הטעינה המוקדמת מבקשת בדיוק את הקבצים של
    הגיליון: כתובת אחרת הייתה מורידה גופן שאיש לא משתמש בו, ואת הנכון רק אחרי הגיליון."""
    css = _sheet("gveret-levin.css")
    ranges = " ".join(re.findall(r"unicode-range: ([^;]+);", css))
    assert "U+0590-05FF" in ranges and "U+0000-00FF" in ranges
    assert css.count("font-display: swap") == css.count("@font-face") > 0
    links = re.findall(r"<link [^>]+>", (TEMPLATES / PRELOAD).read_text(encoding="utf-8"))
    assert links and all(f' {attribute}' in link for link in links for attribute in ('rel="preload"', 'as="font"', "crossorigin"))
    preloaded = {re.search(r"filename='(fonts/[^']+)'", link).group(1) for link in links}
    assert preloaded == {url.removeprefix("../") for url in re.findall(r"url\(([^)]+)\)", css)}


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


def test_buttons_are_in_the_font_of_the_site():
    """``<button>`` לא יורש גופן, ובלי כלל משלו הדפדפן מציג אותו ב-Arial. שם הגופן כתוב במפורש ולא ``inherit``: כפתור ההעתקה יושב
    בתוך בלוק קוד, והיה מקבל את הגופן של הקוד."""
    fonts = {
        selector: declarations["font-family"] for selector, declarations in css_rules(template_css(TEMPLATES / "base.html"))
        if selector in ("body", "button") and "font-family" in declarations
    }
    assert fonts == {"body": "'Heebo', sans-serif", "button": "'Heebo', sans-serif"}


def test_the_page_recognises_the_icons_by_the_address_of_the_sheet():
    """``base.html`` מחפש את הגיליון לפי הכתובת, וכשהוא לא מוצא — מסתיר את כל האייקונים (``no-fa-icons``)."""
    base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    link = re.search(r"filename='(css/font-awesome[^']*)'", base)
    probes = re.findall(r'link\[href\*="([^"]+)"\]', base)
    assert link and probes and any(probe in link.group(1) for probe in probes), (link, probes)


#: הגיליונות שבאים מ-Google Fonts: הפונקציה, הכתובת, ושם התיקייה והגיליון.
GOOGLE_FONTS = {"heebo": (script.heebo, script.HEEBO_CSS), "gveret-levin": (script.gveret_levin, script.GVERET_LEVIN_CSS)}


@pytest.fixture(params=GOOGLE_FONTS)
def fetched(request, tmp_path, monkeypatch):
    """הסקריפט מול תיקייה זמנית ובלי רשת. ``version(x)`` — מה שהאתרים מגישים מעכשיו."""
    name = request.param
    run, address = GOOGLE_FONTS[name]
    (tmp_path / "css").mkdir()
    (tmp_path / "templates").mkdir()
    monkeypatch.setattr(script, "STATIC", tmp_path)
    monkeypatch.setattr(script, "TEMPLATES", tmp_path / "templates")

    def version(mark: str) -> None:
        sheet = (
            "/* hebrew */\n@font-face { src: url(https://x/h.woff2) format('woff2'); }\n"
            "/* latin */\n@font-face { src: url(https://x/l.woff2) format('woff2'); }\n"
        )
        monkeypatch.setattr(
            script, "fetch", lambda url: sheet.encode() if url == address else f"{mark} {url}".encode()
        )

    def missing() -> list[str]:
        """מה שהגיליון — וגם הטעינה המוקדמת, כשיש — מבקש ואינו בדיסק."""
        css = (tmp_path / "css" / f"{name}.css").read_text(encoding="utf-8")
        asked = [tmp_path / "css" / url for url in re.findall(r"url\(([^)]+)\)", css)]
        for template in (tmp_path / "templates").iterdir():
            asked += [tmp_path / font for font in re.findall(r"filename='([^']+)'", template.read_text(encoding="utf-8"))]
        return [str(path) for path in asked if not path.is_file()]

    version("old")
    run()
    return tmp_path, version, missing, run, name


def test_an_update_replaces_the_fonts_and_leaves_nothing_behind(fetched):
    root, version, missing, run, name = fetched
    before = {path.name for path in (root / "fonts" / name).iterdir()}
    version("new")
    run()
    after = {path.name for path in (root / "fonts" / name).iterdir()}
    assert missing() == [] and len(after) == 2 and not after & before
    assert [path.name for path in (root / "css").iterdir()] == [f"{name}.css"]
    assert [path.name for path in (root / "templates").iterdir()] == ([PRELOAD] if name == "gveret-levin" else [])


@pytest.mark.parametrize("mark", ["old", "new"])
def test_a_run_that_stops_in_any_write_leaves_every_file_whole(fetched, monkeypatch, mark):
    """כל כתיבה בתורה נקטעת אחרי חצי קובץ: מה שהאתר מגיש — הגופנים, הגיליון, ובכתב היד גם התבנית של הטעינה המוקדמת — נשאר שלם. ``old`` — ריצה חוזרת על אותה גרסה: שם הגופנים נכתבים תחת אותם שמות שהאתר מגיש עכשיו."""
    root, version, missing, run, name = fetched
    sheet, preload = root / "css" / f"{name}.css", root / "templates" / PRELOAD
    before = sheet.read_text(encoding="utf-8")
    version(mark)
    writes = {method: getattr(Path, method) for method in ("write_text", "write_bytes")}
    done: list[str] = []

    def cut_the(nth: int) -> None:
        for method, real in writes.items():
            def write(self, content, *args, _real=real, **kwargs):
                done.append(self.name)
                if len(done) <= nth:
                    return _real(self, content, *args, **kwargs)
                _real(self, content[: len(content) // 2], *args, **kwargs)
                raise OSError("no space left on device")

            monkeypatch.setattr(Path, method, write)

    files = 4 if name == "gveret-levin" else 3
    for nth in range(files):
        done.clear()
        cut_the(nth)
        with pytest.raises(OSError, match="no space"):
            run()
        assert len(done) == nth + 1
        assert sheet.read_text(encoding="utf-8") == before, done
        assert missing() == [], done
        for font in (root / "fonts" / name).iterdir():
            assert font.name.endswith(f"-{hashlib.sha256(font.read_bytes()).hexdigest()[:8]}.woff2"), ("גופן קטוע, או טיוטה שנשארה", font.name, done)
        if name == "gveret-levin":
            assert [path.name for path in preload.parent.iterdir()] == [PRELOAD]
            text = preload.read_text(encoding="utf-8")
            assert text.count("<link ") == 2 and text.endswith(">\n"), done
    done.clear()
    cut_the(files)
    run()
    assert len(done) == files, "בקרה: אלה כל הכתיבות של הריצה"
