"""כל נכס סטטי מקומי בתבנית נושא מזהה גרסה.

**למה זה טסט ולא משמעת.** ``SEND_FILE_MAX_AGE_DEFAULT`` בוובאפ הוא שנה,
והנכסים מוגשים בשמות קבועים. המוסכמה בפרויקט היא ``?v={{ static_version }}``,
אבל היא חיה בכל תבנית בנפרד — ותגית אחת שנשכחה מגישה קוד ישן **עד שנה**
למי שכבר ביקר בדף. הכשל הזה אינו מייצר בקשה, אינו מייצר לוג ואי אפשר
לראות אותו בשום כלי צד-שרת; הסימפטום היחיד הוא "הקוד החדש לא עובד אצל
חלק מהאנשים", ואצל המפתח — שמרענן בכוח — הכול עובד.

זה גם מה שהמדיניות הכתובה של הפרויקט אומרת: ``docs/webapp/static-checklist.rst``
מתיר ``max-age`` ארוך רק לשם עם fingerprint, ובלעדיו דורש ``no-cache``.

**ושם עם fingerprint אינו צריך ``?v=``, ואסור לו לקבל אותו.** הגופנים של האתר
נקראים לפי התוכן שלהם (``scripts/fetch_site_fonts.py``), ולכן קובץ שהשתנה הוא
כתובת אחרת. טעינה מוקדמת של גופן חייבת לשאת בדיוק את הכתובת שב-CSS: עם ``?v=``
זו כתובת שנייה, והדפדפן מוריד את הגופן פעמיים. הפטור נבדק מול התוכן ולא מול
צורת השם (``_named_by_its_content``).

**על ה-allowlist.** התגיות ברשימה למטה היו כאלה עוד לפני הטסט הזה. הן
**חוב מתועד, לא אישור** — הרשימה כאן כדי שהמחלקה לא תוכל לגדול, ולא
כדי להכשיר את מה שכבר בה. כל תגית חדשה בלי מזהה גרסה מפילה את הטסט.
מי שמתקן אחת מהן — מוחק אותה מכאן, וזו הדרך שהרשימה מתקצרת.
"""

import hashlib
import pathlib
import re

WEBAPP = pathlib.Path(__file__).resolve().parents[1] / "webapp"
TEMPLATES = WEBAPP / "templates"

_TAG = re.compile(
    r"""<(?:script|link)\b[^>]*?(?:src|href)\s*=\s*"\s*\{\{\s*url_for\(\s*['"]static['"].*?\}\}([^"]*)"[^>]*>""",
    re.S | re.I,
)
_FILENAME = re.compile(r"""filename\s*=\s*['"]([^'"]+)['"]""")

#: ‏(תבנית יחסית, שם הנכס) — תגיות שנוצרו לפני הטסט הזה.
KNOWN_MISSING = {
    ("admin_rules.html", "css/rule-builder.css"),
    ("admin_rules.html", "js/rule-builder.js"),
    # אייקון ולא קוד, אבל אותה מחלקת התיישנות בדיוק.
    ("base.html", "icons/apple-touch-icon-180.png"),
}


def _named_by_its_content(asset):
    """השם נגמר ב-``-<8 תווים ראשונים של ה-sha256>``, והתוכן הוא באמת זה."""
    path = WEBAPP / "static" / asset
    if not path.is_file():
        return False
    return path.stem.endswith("-" + hashlib.sha256(path.read_bytes()).hexdigest()[:8])


def _unversioned():
    found = set()
    for path in sorted(TEMPLATES.rglob("*.html")):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(TEMPLATES).as_posix()
        for match in _TAG.finditer(text):
            if "v=" in match.group(1):
                continue
            name = _FILENAME.search(match.group(0))
            if name and _named_by_its_content(name.group(1)):
                continue
            found.add((rel, name.group(1) if name else match.group(0)[:80]))
    return found


def test_no_new_static_tag_is_served_without_a_version_id():
    new = _unversioned() - KNOWN_MISSING
    assert not new, (
        "תגיות סטטיות בלי ?v={{ static_version }} — מול max-age של שנה הן "
        "מגישות קוד ישן עד שנה:\n" + "\n".join(sorted(f"  {t} → {a}" for t, a in new))
    )


def test_only_a_name_that_matches_the_content_is_exempt(tmp_path, monkeypatch):
    """שם שנראה כמו fingerprint ואינו תואם את התוכן הוא שם קבוע, ולכן אינו פטור."""
    static = tmp_path / "static"
    static.mkdir()
    digest = hashlib.sha256(b"font").hexdigest()[:8]
    for name in (f"a-{digest}.woff2", "b-deadbeef.woff2", "c.woff2"):
        (static / name).write_bytes(b"font")
    monkeypatch.setitem(globals(), "WEBAPP", tmp_path)
    assert _named_by_its_content(f"a-{digest}.woff2")
    assert not _named_by_its_content("b-deadbeef.woff2")
    assert not _named_by_its_content("c.woff2")
    assert not _named_by_its_content("missing.woff2")


def test_the_allowlist_has_no_stale_entries():
    """רשומה שכבר תוקנה חייבת לרדת מהרשימה, אחרת היא מסתירה נסיגה."""
    stale = KNOWN_MISSING - _unversioned()
    assert not stale, (
        "רשומות ב-allowlist שכבר אינן חריגות — יש למחוק אותן:\n"
        + "\n".join(sorted(f"  {t} → {a}" for t, a in stale))
    )


def test_the_compare_and_markdown_pages_are_versioned():
    """הקבצים שה-PR הזה נוגע בהם — בדיקה ישירה ולא דרך ההפרש.

    בלעדיה, מי שיוסיף אותם ל-allowlist יעבור את הטסט למעלה.
    """
    offenders = {t for t, _ in _unversioned()}
    for template in ("compare.html", "compare_files.html", "compare_paste.html",
                     "md_preview.html", "view_file.html"):
        assert template not in offenders, f"{template} מגיש נכס בלי מזהה גרסה"


def test_the_card_preview_assets_carry_a_version_id_on_both_pages():
    """התצוגה המקדימה בכרטיס נטענת מעמוד הקבצים ומעמוד האוספים — בשניהם עם מזהה גרסה.

    שינוי ב-``card-preview.js`` — למשל ההעתקה של כל הקובץ מהתצוגה — לא היה מגיע
    בלי זה למי שכבר ביקר באחד העמודים. הבדיקה ישירה ולא דרך ההפרש, כמו זו
    שמעליה, כדי שמי שיחזיר את התגיות ל-allowlist ייפול כאן. והיא דורשת שהתגית
    **קיימת** עם מזהה, ולא רק שאין תגית בלעדיו: תגית שנמחקה הייתה עוברת את השני.
    """
    for template in ("files.html", "collections.html"):
        text = (TEMPLATES / template).read_text(encoding="utf-8")
        for asset in ("js/card-preview.js", "css/card-preview.css"):
            tags = [m for m in _TAG.finditer(text)
                    if (n := _FILENAME.search(m.group(0))) and n.group(1) == asset]
            assert tags, f"{template} אינו טוען את {asset}"
            for tag in tags:
                assert "v=" in tag.group(1), f"{template} מגיש את {asset} בלי מזהה גרסה"


def test_the_multi_select_bookmarks_and_search_assets_carry_a_version_id():
    """הנכסים שהשינוי של נובמבר 2026 ערך — עם מזהה גרסה, ובדיקה ישירה כמו זו שמעליה.

    ``multi-select.js`` ו-``bulk-actions.js`` (יציאה ממצב הבחירה אחרי פעולה),
    ``bookmarks.js`` (סימניות כבויות לא נוצרות) ו-``utils/search-submit.js`` (חיפוש
    באנטר) — ארבעתם נטענו, או נטענים, בכתובת קבועה מול ``max-age`` של שנה. שלושת
    הראשונים ישבו ב-allowlist; בלי מזהה, הקוד החדש לא היה מגיע למי שכבר ביקר בעמוד.
    """
    expected = {
        "files.html": ("js/multi-select.js", "js/bulk-actions.js", "css/multi-select.css"),
        "bookmarks_snippet.html": ("js/bookmarks.js", "css/bookmarks.css"),
        "md_preview.html": ("js/utils/search-submit.js",),
        "view_file.html": ("js/utils/search-submit.js",),
    }
    for template, assets in expected.items():
        text = (TEMPLATES / template).read_text(encoding="utf-8")
        for asset in assets:
            tags = [m for m in _TAG.finditer(text)
                    if (n := _FILENAME.search(m.group(0))) and n.group(1) == asset]
            assert tags, f"{template} אינו טוען את {asset}"
            for tag in tags:
                assert "v=" in tag.group(1), f"{template} מגיש את {asset} בלי מזהה גרסה"
