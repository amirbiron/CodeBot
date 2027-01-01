"""בדיקות לעמודי לוחות הפתקים.

הבדיקות כאן מרנדרות את התבניות **באפליקציה האמיתית** ולא ב-Flask מינימלי.
הסיבה: רישום שני ה-blueprints ב-``webapp/app`` עטוף ב-``try/except`` שבולע
כשלים, ולכן ייבוא שבור או תבנית חסרה היו מדלגים בשקט — והבדיקות עם stub
היו ממשיכות לעבור.
"""

import re
from pathlib import Path

import pytest

pytest.importorskip("flask")


@pytest.fixture
def app_client():
    from webapp.app import app

    app.config['TESTING'] = True
    return app.test_client()


@pytest.fixture
def logged_in(app_client):
    with app_client.session_transaction() as sess:
        sess['user_id'] = 7
    return app_client


# -- רישום --

def test_board_pages_are_registered():
    """שני הראוטים קיימים במפת ה-URL של האפליקציה האמיתית."""
    from webapp.app import app

    rules = {str(r) for r in app.url_map.iter_rules()}
    assert '/boards' in rules
    assert '/boards/<board_id>' in rules


def test_board_api_routes_are_registered():
    from webapp.app import app

    rules = {str(r) for r in app.url_map.iter_rules()}
    assert '/api/note-boards' in rules
    assert '/api/note-boards/<board_id>' in rules
    assert '/api/sticky-notes/board/<board_id>' in rules


# -- הרשאות --

def test_boards_page_requires_login(app_client):
    """אורח מנותב להתחברות, עם ``next`` שמחזיר אותו לאותו עמוד."""
    res = app_client.get('/boards')

    assert res.status_code == 302
    assert '/login' in res.headers['Location']
    assert 'next=/boards' in res.headers['Location']


def test_single_board_page_keeps_the_id_in_next(app_client):
    res = app_client.get('/boards/abc123')

    assert res.status_code == 302
    assert 'next=/boards/abc123' in res.headers['Location']


# -- רינדור --

def test_boards_list_renders(logged_in):
    """התבנית מתרנדרת בפועל. תבנית חסרה או Jinja שבור ייפלו כאן."""
    res = logged_in.get('/boards')
    html = res.get_data(as_text=True)

    assert res.status_code == 200
    assert 'לוחות פתקים' in html
    assert 'css/note-boards.css' in html


def test_board_surface_renders_with_its_id(logged_in):
    """מזהה הלוח מגיע ל-JS דרך ``tojson``, ולא כהדבקת מחרוזת."""
    res = logged_in.get('/boards/507f1f77bcf86cd799439011')
    html = res.get_data(as_text=True)

    assert res.status_code == 200
    assert '"507f1f77bcf86cd799439011"' in html
    assert 'js/sticky-notes.js' in html
    assert 'boardSurface' in html


def test_handwriting_toggle_is_per_board(logged_in):
    """מתג כתב-היד קיים, והמפתח שלו נושא את מזהה הלוח.

    **המפתח הוא מה שנבדק כאן, לא רק קיום המתג.** מפתח בלי מזהה הלוח היה
    הופך את ההעדפה לגלובלית: הדלקה בלוח אחד הייתה מדליקה בכולם, וזה כשל
    שנראה זהה לחלוטין בבדיקה ידנית על לוח יחיד.
    """
    res = logged_in.get('/boards/507f1f77bcf86cd799439011')
    html = res.get_data(as_text=True)

    assert res.status_code == 200
    # על האלמנט ולא על המחרוזת, מאותה סיבה כמו בבדיקת גודל הטקסט: המזהה
    # חוזר גם ב-JS שבגוף העמוד, ולכן חיפוש מחרוזת חופשי אינו מוכיח שהמתג
    # קיים במודאל.
    assert re.search(r'<input[^>]*id="handwritingToggle"', html)
    # המפתח נבנה בסקריפט שבראש העמוד, כי שם מחליטים אם לטעון את הגופן.
    # **שתי טענות ולא אחת.** מזהה הלוח נלכד שם למשתנה אחד ששני המפתחות
    # נגזרים ממנו, ולכן צריך להוכיח את שני הצדדים: שהמזהה **המרונדר**
    # באמת נכנס למשתנה, ושהמפתח באמת נגזר ממנו. טענה על אחד מהם לבדו
    # הייתה מסתפקת בביטוי שנראה נכון.
    assert 'var boardId = "507f1f77bcf86cd799439011";' in html
    assert "window.HANDWRITING_KEY = 'board-handwriting:' + boardId;" in html
    # אותה צורה בדיוק כמו שתי ההעדפות שכבר קיימות — אם אחת מהן תשתנה,
    # הבדיקה הזו מזכירה שגם החדשה צריכה להשתנות איתה.
    assert "'board-markdown:' + BOARD_ID" in html
    assert "'board-infinite:' + BOARD_ID" in html


def test_note_font_size_key_is_per_board(logged_in):
    """בורר גודל הטקסט קיים, והמפתח שלו נושא את מזהה הלוח.

    **אותו כשל בדיוק כמו במתג כתב-היד, ולכן אותה בדיקה.** מפתח בלי מזהה
    הלוח היה הופך את הגודל לגלובלי: בחירה בלוח אחד הייתה מגדילה את
    הפתקים בכל הלוחות — וגם זה כשל שנראה תקין לחלוטין כשבודקים ידנית
    על לוח יחיד.
    """
    res = logged_in.get('/boards/507f1f77bcf86cd799439011')
    html = res.get_data(as_text=True)

    assert res.status_code == 200
    # **על האלמנט ולא על המחרוזת.** אותו מזהה מופיע גם ב-JS שבגוף
    # העמוד (``getElementById``), ולכן ``'noteFontSizeSelect' in html``
    # היה מתקיים גם אחרי שהבורר עצמו נמחק מהמודאל — נמדד, לא שוער.
    assert re.search(r'<select[^>]*id="noteFontSizeSelect"', html)
    # אותו מזהה שנלכד עבור מפתח כתב-היד, ואותה צורה — שני המפתחות
    # נגזרים ממנו, ולכן כל אחד מהם נבדק מול שני הצדדים.
    assert 'var boardId = "507f1f77bcf86cd799439011";' in html
    assert "window.NOTE_FONT_SIZE_KEY = 'board-font-size:' + boardId;" in html


def test_the_board_ignores_the_font_size_from_the_general_settings(logged_in):
    """גודל הטקסט שנבחר בעמוד ההגדרות **אינו** חל על לוחות.

    ההגדרה הכללית חלה על דפדפן הריפו ועל קובצי Markdown; ללוח יש בורר
    משלו במודאל, לכל לוח בנפרד. שתי החלטות על אותה מחלקה היו נאבקות,
    והמנצחת הייתה זו שרצה אחרונה — כלומר תלויה בסדר ההכללה ולא בכוונה.

    הבדיקה על העמוד **המרונדר**, כי מי שמכריע הוא תנאי ב-Jinja שקורא את
    המשטח; בדיקה על ה-JS לבדו לא הייתה רואה אותו בכלל.
    """
    html = logged_in.get('/boards/507f1f77bcf86cd799439011').get_data(as_text=True)

    assert 'window.STICKY_NOTE_FONT_SIZE = "";' in html, (
        "הלוח קיבל את הגודל מעמוד ההגדרות"
    )


def test_the_board_gets_its_default_font_size_from_the_server(logged_in, monkeypatch):
    """**ברירת המחדל של הלוח מגיעה מ-``NOTE_FONT_SIZE_DEFAULT``, בעמוד המרונדר.**

    הלוח מכריע את הגודל בדפדפן (``localStorage`` לכל לוח), אבל מי שלא בחר מקבל את מה שהשרת
    רינדר ל-``STICKY_NOTE_FONT_SIZE_DEFAULT`` — אותו קבוע שמכריע את עמוד ההגדרות. הקבוע מוחלף
    כאן בערך אחר, כדי שהבדיקה תראה שהעמוד קורא אותו בזמן הרינדור, ולא ערך שהוקלד בתבנית שבמקרה
    שווה לו. מה שהלוח עושה עם הערך — ``tests/board-handwriting.test.js``.
    """
    import json

    import webapp.app as webapp_app

    url = '/boards/507f1f77bcf86cd799439011'
    html = logged_in.get(url).get_data(as_text=True)
    expected = f'window.STICKY_NOTE_FONT_SIZE_DEFAULT = {json.dumps(webapp_app.NOTE_FONT_SIZE_DEFAULT)};'
    assert expected in html

    monkeypatch.setattr(webapp_app, 'NOTE_FONT_SIZE_DEFAULT', 'large', raising=True)
    html = logged_in.get(url).get_data(as_text=True)
    assert 'window.STICKY_NOTE_FONT_SIZE_DEFAULT = "large";' in html


def test_handwriting_font_is_requested_only_when_enabled(logged_in):
    """הגופן זמין לעמוד, אבל **אינו** נטען בתגית סטטית.

    שני חצאים לחוזה, ובלי שניהם הבדיקה חסרת ערך: הכתובת חייבת להיות
    בעמוד, אחרת המתג מחליף למשפחה שאינה קיימת ושום דבר לא משתנה; והיא
    חייבת להיות **רק** בתוך הסקריפט המותנה, אחרת כל עמוד לוח מושך אותה
    גם למי שלא הדליק את ההגדרה מעולם.
    """
    res = logged_in.get('/boards/507f1f77bcf86cd799439011')
    html = res.get_data(as_text=True)

    assert 'family=Gveret+Levin' in html
    # אין תגית ``<link>`` סטטית לגופן — זה מה שהוסר, וזה מה שיחזור
    # בשקט אם מישהו "יפשט" את הסקריפט המותנה בחזרה לקישור רגיל.
    assert re.search(r'<link[^>]*Gveret', html) is None
    # והתנאי עצמו קיים: בלעדיו הסקריפט טוען תמיד, וזה אותו מצב בדיוק.
    assert "localStorage.getItem(window.HANDWRITING_KEY) === '1'" in html
    # גם החיבור המוקדם לשרת של קובץ הגופן נפתח רק שם: Heebo מוגש מהאתר, ולכן
    # בלי כתב יד אין לעמוד מה לבקש מ-Google Fonts.
    assert re.search(r'<link[^>]*(googleapis|gstatic)', html) is None
    loader = html[html.index('window.ensureHandwritingFont = function'):html.index('window.applyStickyHandwriting = function')]
    assert "early.rel = 'preconnect'" in loader and "early.href = 'https://fonts.gstatic.com'" in loader


def test_board_id_is_escaped_not_interpolated(logged_in):
    """מזהה עוין אינו נשבר החוצה מה-JS.

    ``{{ board_id | tojson }}`` הוא מה שמונע את זה. בלעדיו מזהה שמכיל
    מרכאות או ``</script>`` היה מייצר XSS מאוחסן-בנתיב.
    """
    res = logged_in.get('/boards/x";alert(1)')
    html = res.get_data(as_text=True)

    assert res.status_code == 200
    # המרכאה מומלטת, ולכן ההשמה נשארת מחרוזת אחת ולא נשברת לקוד
    assert 'const BOARD_ID = "x\\";alert(1)"' in html
    assert 'const BOARD_ID = "x";alert(1)' not in html


# -- כניסה מהנאבבר --

def test_navbar_links_to_boards(logged_in):
    """בלי הפריט הזה הפיצ'ר קיים ב-URL ואף אחד לא מוצא אותו."""
    res = logged_in.get('/boards')
    html = res.get_data(as_text=True)

    assert 'href="/boards"' in html
    assert 'לוחות פתקים' in html


# -- מעבר מהיר ולוחות נעוצים --
#
# **האסרשנים כאן מעוגנים לאלמנט, לא למחרוזת חופשית.** בגרסה ראשונה הם היו
# ``'boardSwitchBtn' in html`` וכדומה, ושלוש מוטציות עברו אותם: שם מזהה
# שהשתנה ל-``...BtnX`` עדיין מכיל את המקור כתת-מחרוזת, ו-``base.html``
# תורם בעצמו ``href="/boards"`` ושלושה ``role="dialog"`` שסיפקו את
# הבדיקות במקום התבנית הנבדקת.

def _tag_with_id(html, el_id):
    """התגית הפותחת של אלמנט לפי מזהה — או ``''`` אם אין כזה.

    מאפשר לבדוק תכונות **על האלמנט עצמו**, ולא במקום כלשהו בעמוד.
    """
    import re
    m = re.search(r'<[a-zA-Z]+[^>]*\bid="' + re.escape(el_id) + r'"[^>]*>', html)
    return m.group(0) if m else ''


def test_board_page_serves_the_quick_switch(logged_in):
    """הכפתור ושני המודאלים מוגשים בעמוד לוח בודד.

    נופל אם מזהה ישונה — כולל שינוי שמוסיף תו, כי המרכאה הסוגרת חלק
    מהחיפוש.
    """
    html = logged_in.get('/boards/507f1f77bcf86cd799439011').get_data(as_text=True)

    for el_id in ('boardSwitchBtn', 'boardSwitchTiles', 'boardPinManager', 'boardPinList'):
        assert _tag_with_id(html, el_id), f'חסר אלמנט עם id={el_id}'


def test_the_quick_switch_is_not_on_the_boards_list(logged_in):
    """עמוד ``/boards`` כבר מציג את כל הלוחות, ולכן אין בו קפיצה מהירה."""
    html = logged_in.get('/boards').get_data(as_text=True)

    assert not _tag_with_id(html, 'boardSwitchBtn')
    assert not _tag_with_id(html, 'boardPinManager')


def test_the_full_boards_link_stays_in_the_toolbar(logged_in):
    """הרשת נשארת — היא לעמוד המלא, והחדש לקפיצה מהירה. שני דברים שונים.

    **הבדיקה על הקישור שבסרגל הלוח**, ולא על ``href="/boards"`` כלשהו:
    ל-``base.html`` יש קישור כזה משלו בתפריט הקיצורים, והוא היה מספק
    בדיקה רחבה גם אם הקישור בסרגל נמחק.
    """
    import re

    html = logged_in.get('/boards/507f1f77bcf86cd799439011').get_data(as_text=True)
    # ``(.*?)</div>`` עוצר ב-``</div>`` **הראשון**, שהוא של הסרגל. הגרסה
    # הקודמת דרשה גם ``\s*<!--`` אחריו — אבל אחרי הסרגל בא ישירות
    # ``<div class="board-settings-modal"`` ולא הערה, ולכן הלכידה נמשכה
    # ובלעה את מודאל ההגדרות כולו: 3420 תווים במקום 2260. אז כפתור
    # שהיה עובר לתוך המודאל עדיין היה "נמצא בסרגל".
    toolbar = re.search(r'<div class="board-toolbar">(.*?)</div>', html, re.S)
    assert toolbar, 'סרגל הלוח לא נמצא'
    assert 'board-settings-modal' not in toolbar.group(1), 'הלכידה חורגת מהסרגל'
    inner = toolbar.group(1)

    assert 'href="/boards"' in inner          # הקישור לעמוד המלא
    assert 'id="boardSwitchBtn"' in inner     # והכפתור החדש, לצידו


def test_each_board_modal_declares_itself_as_a_dialog(logged_in):
    """``role="dialog"`` ו-``aria-modal`` הם מה שמצדיק את מלכודת הפוקוס.

    **נבדק על כל מודאל בנפרד**, ולא בספירה: ל-``base.html`` יש שלושה
    ``role="dialog"`` משלו, וספירה כוללת הייתה עוברת גם אם מודאל של
    הלוח מאבד את ההצהרה.
    """
    html = logged_in.get('/boards/507f1f77bcf86cd799439011').get_data(as_text=True)

    for el_id in ('boardSettings', 'boardSwitch', 'boardPinManager'):
        tag = _tag_with_id(html, el_id)
        assert 'role="dialog"' in tag, f'{el_id} אינו מוצהר כדיאלוג'
        assert 'aria-modal="true"' in tag, f'{el_id} חסר aria-modal'


# -- note-boards.css בכל עמודי הלוחות --

_TEMPLATES = Path(__file__).resolve().parent.parent / 'webapp' / 'templates'
_STATIC_JS = Path(__file__).resolve().parent.parent / 'webapp' / 'static' / 'js'

#: כל עמוד שיורש מ-``base_boards.html``, והראוט שמגיש אותו — לפי שם ה-endpoint, ו-``url_for`` גוזר
#: ממנו את הנתיב. עמוד בן חדש נכנס לכאן: ``test_every_page_that_extends_base_boards_is_listed``
#: נכשל בלעדיו.
_BOARD_PAGES = {
    'note_boards.html': ('boards_ui.boards_page', {}),
    'note_board.html': ('boards_ui.board_page', {'board_id': '507f1f77bcf86cd799439011'}),
    'note_archive.html': ('boards_ui.archive_page', {}),
    'notes_search.html': ('notes_search.notes_search_page', {}),
}

#: התגית שטוענת את הקובץ, עם מזהה הגרסה — בלעדיו הדפדפן היה מגיש עותק ישן אחרי דיפלוי
#: (``stale-asset-cache-policy`` ב-amir-bug-patterns).
_NOTE_BOARDS_LINK = re.compile(r'<link rel="stylesheet" href="[^"]*/static/css/note-boards\.css\?v=[^"]+">')
#: המחלקה כמילה שלמה: ``editor-clipboard-actions`` מכיל את הרצף ``board-action`` ואינו המחלקה.
_BOARD_ACTION = re.compile(r'(?<![\w-])board-action(?![\w-])')
_EXTENDS_BASE_BOARDS = re.compile(r'''{%-?\s*extends\s+["']base_boards\.html["']''')
_JINJA_COMMENT = re.compile(r'{#.*?#}', re.S)


def _templates_matching(pattern) -> set:
    """התבניות שהדפוס נמצא בהן כפי ש-Jinja מריצה אותן, כלומר בלי הערות ``{# #}``: הערה שמזכירה
    את המחלקה אינה שימוש בה."""
    return {
        str(path.relative_to(_TEMPLATES))
        for path in _TEMPLATES.rglob('*.html')
        if pattern.search(_JINJA_COMMENT.sub('', path.read_text(encoding='utf-8')))
    }


def test_every_page_that_extends_base_boards_is_listed():
    """הרשימה שמעל היא כל מי שיורש מ-``base_boards.html``. עמוד בן שלא נוסף אליה לא היה נבדק
    בבדיקה שאחרי זו — וזה בדיוק העמוד שעלול לדרוס את ``extra_css`` בלי ``{{ super() }}``."""
    assert _templates_matching(_EXTENDS_BASE_BOARDS) == set(_BOARD_PAGES)


def test_board_action_is_used_only_where_note_boards_css_is_loaded():
    """``board-action`` מעוצב רק ב-``note-boards.css``, ולכן כל תבנית שמשתמשת בו — גם בסקריפט
    המוטבע בה — יורשת מ-``base_boards.html``, שטוען אותו.

    **וגם הצד של הסקריפטים.** קובץ ב-``static/js`` שבונה כפתור כזה נטען בכל עמוד שמבקש אותו, גם
    בעמוד שאינו מעמודי הלוחות, ולכן הוא נכשל כאן עד שמישהו יוודא את העמודים שטוענים אותו.
    """
    assert _templates_matching(_BOARD_ACTION) <= set(_BOARD_PAGES)
    scripts = {
        str(path.relative_to(_STATIC_JS))
        for path in _STATIC_JS.rglob('*.js')
        if _BOARD_ACTION.search(path.read_text(encoding='utf-8', errors='replace'))
    }
    assert scripts == set(), scripts


@pytest.mark.parametrize('page_template', sorted(_BOARD_PAGES))
def test_every_board_page_loads_note_boards_css_once(logged_in, page_template):
    """כל עמוד שיורש מ-``base_boards.html`` מקבל את ``note-boards.css`` פעם אחת בדיוק, עם מזהה גרסה.

    **פעם אחת, ולא "לפחות פעם".** הקובץ נטען בבלוק ``extra_css`` של הבסיס, ועמוד בן שדורס את הבלוק
    קורא ``{{ super() }}``. בלי הקריאה — אפס, וכך היה ב-``notes_search.html``: "חפש" ו"ללוחות"
    בעיצוב ברירת המחדל של הדפדפן. עם הקריאה **וגם** תגית משלו — פעמיים, כלומר עותק שני שקובע את
    המקום של הקובץ במפל בלי שאיש התכוון.

    **ונבדק שהראוט אכן מרנדר את התבנית הזו** (``template_rendered``), כדי שנתיב שזז לתבנית אחרת
    לא יעבור כאן על העמוד הלא נכון.
    """
    from flask import template_rendered, url_for
    from webapp.app import app

    endpoint, values = _BOARD_PAGES[page_template]
    with app.test_request_context():
        path = url_for(endpoint, **values)

    rendered = []

    def record(sender, template, context, **extra):
        rendered.append(template.name)

    with template_rendered.connected_to(record, app):
        res = logged_in.get(path)

    assert res.status_code == 200, (path, res.status_code)
    assert rendered == [page_template], rendered
    links = _NOTE_BOARDS_LINK.findall(res.get_data(as_text=True))
    assert len(links) == 1, links
