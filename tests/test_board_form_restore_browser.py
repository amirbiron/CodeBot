"""חזרה לעמוד הלוח האמיתי בכרומיום: הדפדפן אינו מחזיר לפתקים טקסט של פתקים אחרים.

**מה נבדק כאן ולא ב-``tests/test_sticky_notes_live_sync_browser.py``.** שם רץ הקוד של הפתקים בעמוד מינימלי, מול הראוטים
האמיתיים. כאן רץ העמוד ``/boards/<id>`` כולו, כמו שהשרת מרנדר אותו — התבנית, ``base.html`` וכל הסקריפטים שלה, במגע של
טאבלט — ורק ה-API מזויף (``board_page`` ב-``tests/test_note_menu_pages_browser.py``). זה העמוד שבו קרה האירוע של
3.12.2026: כרומיום החזיר לתיבות של הפתקים ערכים לפי הסדר שלהן בעמוד, והסדר השתנה בין הטעינות
(``trackFieldValue`` ב-``webapp/static/js/sticky-notes.js``; מה כרומיום עושה, בלי הקוד שלנו —
``tests/test_browser_form_restore.py``).

**התרחיש.** שלושה פתקים. בטעינה אחת המשתמש נכנס לעריכה בפתק השלישי לפני שהרשימה מגיעה מהשרת, ולכן הפתק נשאר במקומו
והשניים האחרים מצוירים אחריו: הסדר בעמוד הוא 3,1,2. אחר כך יוצאים מהעמוד וחוזרים אליו; העמוד מצויר מהקאש בסדר 1,2,3.
דפדפן שמחזיר לפי המיקום היה שם בפתק 1 את הגוף של 3, ב-2 את של 1, וב-3 את של 2.

מדולג כשאין Chromium (וב-CI אין: ראו ``docs/testing.rst``). תוכן סינתטי בלבד.
"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import poll  # noqa: E402
from test_note_menu_pages_browser import BOARD, board_note, board_page  # noqa: E402

IDS = ["n1", "n2", "n3"]
BODY = {nid: f"גוף סינתטי של {nid}" for nid in IDS}
LIST_PATH = f"/api/sticky-notes/board/{BOARD}"

ORDER_JS = "() => Array.from(document.querySelectorAll('#boardSurface .sticky-note')).map((n) => n.dataset.noteId)"
#: מה שהמשתמש רואה בכל תיבה — הערך של הדפדפן עצמו, דרך התכונה של אב-הטיפוס. ``field.value`` מהעמוד מחזיר תמיד את
#: הערך המוכר (``trackFieldValue``), ולכן אינו מראה מה באמת בשדה.
BODIES_JS = """() => Object.fromEntries(Array.from(document.querySelectorAll('#boardSurface .sticky-note')).map((n) => {
    const field = n.querySelector('.sticky-note-content');
    return [n.dataset.noteId, Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value').get.call(field)]; }))"""
#: השדות נבנים בלי ``name`` — כמו עד דצמבר 2026. כך כרומיום מחזיר להם ערכים לפי המיקום בעמוד.
RESTORABLE_FIELDS_JS = """(() => { const set = Element.prototype.setAttribute;
    Element.prototype.setAttribute = function (name, value) {
      if (name === 'name' && (this.tagName === 'TEXTAREA' || this.tagName === 'INPUT')) return;
      return set.call(this, name, value); }; })()"""
#: מה ש-``_healFields`` רושם כשהוא מחזיר לשדה את הערך שהעמוד הציב בו.
SET_BACK = "neither the page nor an input event put there"


def _notes():
    notes = []
    for i, nid in enumerate(IDS):
        note = board_note(nid, y=40 + 300 * i)
        note.update(content=BODY[nid], updated_at="2026-11-14T10:00:00.123000+00:00")
        notes.append(note)
    return notes


class _HeldList:
    """מחזיק את התשובה של רשימת הפתקים עד ``release`` — כדי להיכנס לעריכה בפתק מהציור מהקאש, לפני שהרשימה מגיעה."""

    def __init__(self, page):
        self.held = []
        self.holding = False
        page.route(f"**{LIST_PATH}*", self._handle)

    def _handle(self, route):
        if self.holding and "versions=1" not in route.request.url:
            self.held.append(route)
        else:
            route.fallback()

    def release(self):
        self.holding = False
        held, self.held = self.held, []
        for route in held:
            route.fallback()


@pytest.mark.parametrize("restorable", [False, True], ids=["השדות כמו שהקוד בונה אותם", "שדות בלי name"])
def test_coming_back_to_the_real_board_page_leaves_every_note_with_its_own_text(
        admin_live_server, chromium_executable, restorable):
    """אחרי היציאה מהעמוד והחזרה, כל פתק מחזיק את הגוף שלו — במסך, ובמה שהמנהל רואה כ"מה שבמסך".

    * **השדות כמו שהקוד בונה אותם** — עם ``name`` לפי מזהה הפתק: הדפדפן מחזיר לכל שדה את הערך הישן שלו. כאן שום פתק לא
      השתנה בין שתי הטעינות, ולכן הערך הזה שווה למה שהעמוד הציב, ואין אזהרה ב-console.
    * **שדות בלי** ``name``: הדפדפן מחזיר לפי המיקום, והעמוד מחזיר לכל שדה את מה שהוא הציב בו — האזהרה היא הראיה שזה
      קרה, ושהבדיקה בדקה את מה שהתכוונה."""
    console = []
    with board_page(admin_live_server, chromium_executable, _notes()) as page:
        page.on("console", lambda m: console.append(m.text))
        if restorable:
            page.context.add_init_script(RESTORABLE_FIELDS_JS)
        gate = _HeldList(page)
        gate.holding = True
        page.reload(wait_until="domcontentloaded")
        last = f'#boardSurface .sticky-note[data-note-id="{IDS[2]}"] .sticky-note-content'
        page.wait_for_selector(last, timeout=20000)
        page.tap(last)
        # ``poll`` ולא ``wait_for_function``: ה-CSP של העמוד האמיתי אוסר ``eval``, ו-Playwright מעריך כך את התנאי בתוך הדף.
        poll(page, "(id) => window._boardNotes.notes.get(id).editing === true", "הפתק השלישי בעריכה", IDS[2])
        gate.release()
        poll(page, f"(expected) => ({ORDER_JS})().join(',') === expected || ({ORDER_JS})()",
             "הפתק שבעריכה נשאר ראשון, והשאר צוירו אחריו", "n3,n1,n2")
        page.evaluate("() => document.activeElement && document.activeElement.blur()")
        # עמוד אחר באותו שרת — קובץ סטטי, שאינו דורש דבר מהבדיקה.
        page.goto(f"{admin_live_server.base_url}/static/css/sticky-notes.css")
        page.go_back(wait_until="load")
        page.wait_for_selector(last, timeout=20000)
        page.wait_for_timeout(1200)       # ההחזרה של הדפדפן, ``pageshow``, והרשימה מהשרת
        assert page.evaluate("() => performance.getEntriesByType('navigation')[0].type") == "back_forward"
        bodies = page.evaluate(BODIES_JS)
        seen_by_the_manager = page.evaluate(
            "(ids) => Object.fromEntries(ids.map((id) => [id, window._boardNotes._localFields(window._boardNotes.notes.get(id)).content]))",
            IDS)
        touched = page.evaluate(
            "(ids) => ids.filter((id) => window._boardNotes._isTouched(window._boardNotes.notes.get(id)))", IDS)
    warnings = [text for text in console if SET_BACK in text]
    assert bodies == BODY, "פתק מציג טקסט של פתק אחר"
    assert seen_by_the_manager == BODY
    assert touched == [], "פתק נחשב נגוע בלי שאיש הקליד בו"
    if restorable:
        assert warnings, "בקרה: הדפדפן לא החזיר ערכים לשדות — הבדיקה לא בדקה את מה שהתכוונה"
    else:
        assert not warnings, f"שדה של פתק קיבל ערך שאינו מה שהעמוד הציב בו: {warnings}"
