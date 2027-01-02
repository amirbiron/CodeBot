r"""נכסי הפתקים חייבים לשאת cache-buster דינמי בכל תבנית שטוענת אותם.

**למה הבדיקה הזו קיימת:** ``SEND_FILE_MAX_AGE_DEFAULT`` הוא שנה, בלי
``must-revalidate``. תבנית שטוענת ``sticky-notes.js`` בכתובת קבועה תמשיך
להגיש לדפדפן את העותק שנשמר לפני הדיפלוי — עד שנה. הכשל שקט לחלוטין:
השרת מגיש את הקוד החדש, הבדיקות עוברות, וה-PR נראה ממוזג — והמשתמש רואה
את ההתנהגות הישנה. זה בדיוק מה שקרה עם רינדור המארקדאון בפתקי קבצים,
בזמן שאותו קוד עבד בלוחות ובדפדפן הריפו כי שם הכתובת נושאת ``?v=``.

**ולמה היא מנוסחת כך:** שומר שהתוצאה השלילית שלו אינה אמינה גרוע משומר
שאינו קיים, כי הוא קונה ביטחון בלי לספק אותו. לכן:

- **שתי צורות הכתיבה** — ``url_for`` וגם נתיב ``/static/`` קשיח. הצורה
  השנייה כבר קיימת בריפו (``snippets.html``, ``community_library.html``),
  ולכן מי שיכתוב כך גם עבור פתקים היה עובר בשקט.
- **שני סוגי מרכאות**, ו**סריקה על הטקסט המלא** ולא שורה-שורה: תגית
  ``url_for`` שנשברת לשתי שורות היא עדיין אותה תגית. חציית השורות עובדת
  דרך ``\s*`` ומחלקות תווים שוללות, ששתיהן בולעות ``\n`` כברירת מחדל —
  **לא** דרך ``re.S``, שאין לו מה לעשות כאן כי אין בביטוי נקודה מחוץ
  למחלקת תווים. הדגל נוסה והוסר: הוא לא שינה דבר.
- **דרישה ל-``static_version`` ולא רק ל-``?v=``**: ``?v=1`` הוא מחרוזת
  קבועה שאינה משתנה בין דיפלוים, כלומר בדיוק המצב שהקובץ נועד למנוע.
"""

import re
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / "webapp" / "templates"
REPO = TEMPLATES.parent.parent

# ``{{ url_for('static', filename='...') }}`` — שני סוגי מרכאות, ו-``\s*``
# בכל מפרק כדי שתגית שנשברה לשורות תיתפס כמו תגית בשורה אחת.
# ה-``tail`` נאסף עד המרכאה הסוגרת של האטריביוט, ולכן הוא כולל ביטויי
# Jinja עם רווחים בתוכם — ``?v={{ static_version }}``.
URL_FOR_RE = re.compile(
    r"""url_for\(\s*(['"])static\1\s*,\s*filename\s*=\s*(['"])"""
    r"""(?P<name>[^'"]+\.(?:js|css))\2\s*\)\s*\}\}(?P<tail>[^"']*)""",
)

# ``src="/static/js/x.js..."`` — הצורה הקשיחה, שאינה עוברת דרך ``url_for``.
HARDCODED_RE = re.compile(
    r"""(?:src|href)\s*=\s*(['"])/static/(?P<name>[^'"?]+\.(?:js|css))(?P<tail>[^'"]*)\1"""
)

# הנכסים שחייבים cache-buster. הרשימה מכוונת ולא גורפת: היא מכסה את מה
# שהוכח שנשבר, ואפשר להרחיב אותה כשמשטח נוסף נדרס באותו אופן.
GUARDED = (
    "js/sticky-notes.js",
    # מנוע התצוגה של הפתק, שנחלץ מ-sticky-notes.js: אותו נכס, באותן תבניות, ואותה סכנה — מנוע ישן
    # מול מודול חדש (או להפך) הוא פתק שלא נטען בכלל.
    "js/sticky-md-render.js",
    # הפלטה, בורר הצבע וההתפוררות, שנחלצו מ-sticky-notes.js: אותן תבניות ואותה סכנה.
    "js/utils/note-paper.js",
    "css/sticky-notes.css",
    # העיצוב של המנוע, שהועבר מ-sticky-notes.css: אותן תבניות ואותה סכנה — עיצוב ישן מול מנוע חדש, או
    # דיו של פתק שחסר כי הקובץ הישן עוד מוגש מהמטמון.
    "css/sticky-md-render.css",
    # הזיהוי של הערות ומחרוזות בבלוקי קוד, שהמנוע קורא ממנו: אותן תבניות.
    "js/code_tokens.bundle.js",
    # עמוד הבית: הסקריפט והעיצוב נבנים יחד עם ה-HTML של הפתקים, וקובץ ישן מול HTML חדש הוא פתקים שלא מגיבים.
    "js/home_notes.bundle.js",
    "css/home_notes.bundle.css",
    # נוספו אחרי שהתברר שתיקון המפריד בדפדפן הריפו לא היה מגיע לדפדפן:
    # שתי התגיות האלה נטענו בכתובת קבועה, בדיוק כמו נכסי הפתקים.
    "js/repo-browser.js",
    "css/repo-browser.css",
    # תצוגת ה-Markdown, שנטענת גם בדפדפן הריפו וגם בכרטיסי התיעוד בעמוד הקבצים. אותו נכס
    # משני עמודים, אחד עם מזהה ואחד בלעדיו, היה עובד בעמוד אחד בלבד אחרי דיפלוי.
    # ``markdown-deps.js`` גוזר מה-``?v=`` של התגית שלו גם את הכתובת של הבאנדל, ולכן
    # תגית שלו בלי מזהה הייתה מגישה באנדל ישן. ``md_preview.html`` מרכיב את כתובת הבאנדל
    # בתוך מחרוזת JS, ו-``URL_FOR_RE`` תופס גם אותה. ל-``mermaid.bundle.js`` אין היום תגית:
    # ``markdown-deps.js`` בונה את הכתובת שלו, והוא כאן למקרה שתתווסף.
    "js/markdown-deps.js",
    "js/md_preview.bundle.js",
    "js/mermaid.bundle.js",
    "css/md_preview.bundle.css",
    # הגופן והאייקונים של כל עמוד (``scripts/fetch_site_fonts.py``). השמות של קובצי הגופן כתובים בתוכם עם hash, ולכן
    # גיליון ישן מהמטמון היה מבקש קבצים שכבר נמחקו.
    "css/heebo.css",
    "css/font-awesome.min.css",
    "js/live-preview.js",
    "js/md-anchors.js",
    "js/md-mark-plugin.js",
    "js/md-linkify-plugin.js",
    "js/md-link-target-plugin.js",
    "js/md-auto-dir-plugin.js",
    "js/md-math-plugin.js",
    "js/utils/safe-highlight.js",
    "js/utils/rtl-code.js",
    "js/admonition-icons.js",
    # הזמן היחסי עבר למודול משותף (``utils/relative-time.js``), ו-``repo-history.js``
    # — אחד מצרכניו — נטען ב-``repo/base_repo.html`` בכתובת קבועה: התגית היחידה של
    # קובץ מקומי בעמוד בלי מזהה. בלי התיקון, השינוי בו לא היה מגיע לדפדפן עד שנה.
    "js/utils/relative-time.js",
    "js/repo-history.js",
)


def scan_text(text):
    """מחזיר ``(name, tail, offset)`` לכל נכס שמור ללא cache-buster דינמי.

    זהו מסלול הקוד היחיד — גם הסריקה על התבניות וגם הבדיקה-העצמית עוברות
    כאן. אחרת הבדיקה-העצמית הייתה מאמתת ביטוי אחר מזה שרץ בפועל.
    """
    out = []
    for rx in (URL_FOR_RE, HARDCODED_RE):
        for m in rx.finditer(text):
            name = m.group("name")
            if name not in GUARDED:
                continue
            # **``static_version`` ולא ``?v=``.** מחרוזת קבועה אחרי ``?v=``
            # אינה משתנה בין דיפלוים, ולכן אינה מבטלת שום קאש.
            if re.search(r"\{\{\s*static_version\s*\}\}", m.group("tail")):
                continue
            out.append((name, m.group("tail"), m.start()))
    return out


def _offenders():
    out = []
    for tpl in sorted(TEMPLATES.rglob("*.html")):
        text = tpl.read_text(encoding="utf-8")
        for name, _tail, offset in scan_text(text):
            lineno = text.count("\n", 0, offset) + 1
            out.append(f"{tpl.relative_to(REPO)}:{lineno} → {name}")
    return out


def test_guarded_assets_are_cache_busted():
    offenders = _offenders()
    assert not offenders, (
        "נכסים שמורים בלי ?v={{ static_version }} — הדפדפן ימשיך להגיש עותק "
        "ישן עד שנה:\n  " + "\n  ".join(offenders)
    )


# כל מקרה: (תיאור, טקסט, האם אמור להיתפס)
CASES = [
    (
        "url_for במרכאות בודדות, בלי buster",
        """<script src="{{ url_for('static', filename='js/sticky-notes.js') }}"></script>""",
        True,
    ),
    (
        "url_for במרכאות כפולות, בלי buster",
        """<script src='{{ url_for("static", filename="js/sticky-notes.js") }}'></script>""",
        True,
    ),
    (
        "url_for שנשבר לשתי שורות",
        """<script src="{{ url_for('static',\n    filename='js/sticky-notes.js') }}"></script>""",
        True,
    ),
    (
        "נתיב /static קשיח",
        """<script src="/static/js/sticky-notes.js"></script>""",
        True,
    ),
    (
        "buster קבוע — לא משתנה בין דיפלוים",
        """<script src="{{ url_for('static', filename='js/sticky-notes.js') }}?v=1"></script>""",
        True,
    ),
    (
        "CSS בלי buster",
        """<link rel="stylesheet" href="{{ url_for('static', filename='css/sticky-notes.css') }}">""",
        True,
    ),
    (
        "תקין — url_for עם static_version",
        """<script src="{{ url_for('static', filename='js/sticky-notes.js') }}?v={{ static_version }}"></script>""",
        False,
    ),
    (
        "תקין — נתיב קשיח עם static_version",
        """<script src="/static/js/sticky-notes.js?v={{ static_version }}"></script>""",
        False,
    ),
    (
        "נכס אחר לגמרי — לא בתחום השמירה",
        """<script src="{{ url_for('static', filename='js/bulk-actions.js') }}"></script>""",
        False,
    ),
]


def test_the_check_can_actually_fail():
    """בדיקה שהשומר מסוגל ליפול, ובכל צורת כתיבה.

    בלי זה, ביטוי רגולרי שבור היה מחזיר רשימה ריקה תמיד — ירוק לנצח על
    לא כלום, שזה בדיוק המצב שהקובץ הזה נועד למנוע.
    """
    failures = []
    for label, text, should_flag in CASES:
        flagged = bool(scan_text(text))
        if flagged != should_flag:
            failures.append(
                f"{label}: ציפיתי ל-{'זיהוי' if should_flag else 'מעבר'}, קיבלתי ההפך"
            )
    assert not failures, "השומר אינו מזהה נכון:\n  " + "\n  ".join(failures)
