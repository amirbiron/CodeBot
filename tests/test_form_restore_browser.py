"""מה כרומיום מחזיר לתיבות טקסט כשחוזרים לעמוד — נמדד בדפדפן אמיתי, בלי הקוד של הפתקים.

**למה זה כאן.** ב-3.12.2026 פתקים קיבלו גוף של פתקים אחרים (``webapp/static/js/sticky-notes.js``, ``trackFieldValue``).
ההתנהגות שגרמה לזה אינה שלנו אלא של הדפדפן, והתיקון נשען עליה. העובדות נמדדות כאן, כדי שגרסה של כרומיום שתשנה אחת מהן
תפיל בדיקה ולא תתגלה בפתקים של מישהו:

1. **תיבות בלי ``name`` מקבלות בחזרה ערכים לפי הסדר שלהן במסמך**, בלי אירוע ``input`` — גם כשהן נוצרות בסקריפט וגם כשהערך
   הוצב בהן בסקריפט. עמוד שהסדר שלו השתנה מקבל בכל תיבה ערך של תיבה אחרת. זו הסכנה.
2. **``name`` ייחודי לכל תיבה** — אין ערבוב: הערך חוזר לתיבה עם אותו ``name``. **אבל הוא כן חוזר,** ובלי ``input``: התיבה
   מקבלת את מה שהיה בה בעמוד הישן, מעל מה שהעמוד החדש הציב. זה מה שהשדות של הפתק נושאים, ולכן הקוד עצמו הוא שמחזיר
   לשדה את הערך שהעמוד הציב (``_healFields``).
3. **``autocomplete="off"`` על התיבה** — הדפדפן אינו מחזיר לה דבר. השדות של הפתק **אינם** נושאים אותו: בכרום לאנדרואיד
   הוא מסמן למקלדת לא להציע מילים (ההסבר ליד ``trackFieldValue``). העובדה נמדדת כדי שמי שישקול אותו יידע מה הוא נותן.

**העמוד.** שש "פתקים" — לכל אחד שדה שם ``readonly`` ותיבת ``textarea`` — שנוצרים בסקריפט בסדר שנקרא מ-``localStorage``.
העמוד הישן נטען בסדר ``X,F,A,B,C,D,E`` (``X`` ריקה), והחדש בסדר ``A..F``: אם הדפדפן מחזיר לפי מיקום, ``A`` מתרוקנת, ``B``
מקבלת את של ``F``, ו-``C`` את של ``A`` — "שני מקומות לפני", כמו באירוע. **הערכים של העמוד הישן מסומנים ``old`` ושל החדש
``new``** (גם זה מ-``localStorage``), כדי שאפשר יהיה להבחין בין "הדפדפן החזיר את הערך הישן" לבין "הדפדפן לא החזיר דבר".

**שתי דרכים לחזור:** ניווט החוצה וחזרה (Playwright מפעיל את כרומיום בלי bfcache, ולכן העמוד נבנה מחדש), ושחזור הסשן אחרי
סגירת הדפדפן (``--restore-last-session``). רענון רגיל אינו מחזיר ערכים בכלל, ונבדק כבקרה.

מדולג כשאין Chromium. תוכן סינתטי בלבד.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
# **הפיקסצ'רים של הדפדפן, ולא עותק שלהם** — כמו ב-``tests/test_sticky_md_tools_browser.py``.
from test_sticky_note_search_browser import browser, playwright_instance  # noqa: E402,F401

PAGE = r"""<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><title>probe</title></head><body>
<div id="c"></div>
<script>
(function(){
  const kind = new URLSearchParams(location.search).get('fields');
  const order = (localStorage.getItem('order') || 'A,B,C,D,E,F').split(',');
  const gen = localStorage.getItem('gen') || 'old';
  window.__events = [];
  function render() {
    for (const id of order) {
      const wrap = document.createElement('div');
      wrap.className = 'note'; wrap.dataset.id = id;
      const title = document.createElement('input');
      title.type = 'text'; title.readOnly = true; title.className = 'title'; title.value = gen + ' title ' + id;
      const box = document.createElement('textarea');
      box.className = 'content';
      if (kind === 'off') box.setAttribute('autocomplete', 'off');
      if (kind === 'named') box.name = 'note-' + id;
      for (const type of ['input', 'change']) box.addEventListener(type, () => window.__events.push([type, id]));
      box.value = id === 'X' ? '' : gen + ' body of ' + id;
      wrap.appendChild(title); wrap.appendChild(box);
      document.getElementById('c').appendChild(wrap);
    }
  }
  // ``late``: התיבות נוספות לעמוד אחרי שהוא נטען — כמו חלונית שנפתחת בלחיצה.
  if (kind === 'late') addEventListener('load', () => setTimeout(render, 300));
  else render();
})();
</script></body></html>"""

OLD_ORDER = "X,F,A,B,C,D,E"
NEW_ORDER = "A,B,C,D,E,F"
READ_JS = """() => ({
  nav: (performance.getEntriesByType('navigation')[0] || {}).type,
  bodies: Object.fromEntries(Array.from(document.querySelectorAll('.note')).map((n) => [n.dataset.id, n.querySelector('.content').value])),
  titles: Array.from(document.querySelectorAll('.note')).map((n) => n.querySelector('.title').value),
  events: window.__events,
})"""
#: מה שהעמוד החדש מציב בכל תיבה — מה שנשאר בה כשהדפדפן אינו מחזיר דבר.
NEW = {name: f"new body of {name}" for name in NEW_ORDER.split(",")}
#: מה שהיה בכל תיבה בעמוד הישן — מה שהיא מקבלת כשהדפדפן מחזיר לה את הערך שלה.
OLD = {name: f"old body of {name}" for name in NEW_ORDER.split(",")}
#: מה שכל תיבה מחזיקה כשהדפדפן מחזיר לפי המיקום: התור הישן הוא ריק, F, A, B, C, D, (E).
BY_POSITION = {"A": "", "B": "old body of F", "C": "old body of A", "D": "old body of B", "E": "old body of C",
               "F": "old body of D"}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # noqa: D401 — השרת של הבדיקה שקט
        pass

    def do_GET(self):  # noqa: N802 — השם של http.server
        if self.path.startswith("/notes"):
            body = PAGE.encode("utf-8")
        elif self.path.startswith("/other"):
            body = b"<!doctype html><meta charset=utf-8><title>other</title><p>other</p>"
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        # כמו עמוד הלוח (``_disable_html_cache`` ב-``webapp/app.py``): העמוד אינו נשמר, ונטען מהשרת בכל חזרה.
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _first_visit(page, site, fields):
    """העמוד הישן, בסדר ``OLD_ORDER`` ועם הערכים ``old`` — ואחריו ``localStorage`` כבר מחזיק את הסדר ואת הערכים של העמוד
    החדש."""
    page.goto(site + "/other")
    page.evaluate("(o) => { localStorage.setItem('order', o); localStorage.setItem('gen', 'old'); }", OLD_ORDER)
    page.goto(f"{site}/notes?fields={fields}")
    page.wait_for_selector(".note >> nth=6")
    page.evaluate("(o) => { localStorage.setItem('order', o); localStorage.setItem('gen', 'new'); }", NEW_ORDER)


def _back(browser, site, fields, how):
    page = browser.new_context().new_page()
    try:
        _first_visit(page, site, fields)
        if how == "history":
            page.goto(site + "/other")
            page.go_back()
        else:
            page.reload()
        page.wait_for_selector(".note >> nth=5")
        page.wait_for_timeout(700)      # ההחזרה של הדפדפן רצה אחרי סיום הפענוח
        return page.evaluate(READ_JS)
    finally:
        page.context.close()


def _session_restore(playwright_instance, chromium_executable, tmp_path, site, fields):
    """סוגרים את הדפדפן ופותחים אותו מחדש עם שחזור הסשן. ``None`` כשהדפדפן לא שחזר את הלשונית."""
    profile = str(tmp_path / "profile")
    launch = dict(headless=True)
    if chromium_executable:
        launch["executable_path"] = chromium_executable
    ctx = playwright_instance.chromium.launch_persistent_context(profile, **launch)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        _first_visit(page, site, fields)
        page.wait_for_timeout(3500)     # הדפדפן שומר את מצב העמוד לשחזור בהשהיה
    finally:
        ctx.close()
    ctx = playwright_instance.chromium.launch_persistent_context(profile, args=["--restore-last-session"], **launch)
    try:
        restored = []
        for _ in range(40):
            restored = [p for p in ctx.pages if "/notes?fields=" in p.url]
            if restored and restored[0].locator(".note").count() == 6:
                restored[0].wait_for_timeout(700)
                return restored[0].evaluate(READ_JS)
            ctx.pages[0].wait_for_timeout(250)
        # **הדילוג רק כשהדפדפן לא שחזר את הלשונית בכלל.** לשונית ששוחזרה ולא ציירה את העמוד היא כשל של הבדיקה, ולא
        # "אין מה למדוד" — ודילוג עליה היה מעלים אותו.
        assert not restored, f"הלשונית שוחזרה ({restored[0].url}) אבל העמוד לא צויר"
        return None
    finally:
        ctx.close()


def _come_back(how, browser, playwright_instance, chromium_executable, tmp_path, site, fields):
    if how == "history":
        return _back(browser, site, fields, "history")
    state = _session_restore(playwright_instance, chromium_executable, tmp_path, site, fields)
    if state is None:
        pytest.skip("הדפדפן הזה לא שחזר את הלשונית עם --restore-last-session")
    return state


@pytest.mark.parametrize("how", ["history", "session"], ids=["חזרה אחורה", "שחזור סשן"])
def test_textareas_without_a_name_get_values_back_by_their_position_and_no_input_event(
        how, browser, playwright_instance, chromium_executable, tmp_path, site):
    """**הסכנה.** העמוד החדש בסדר אחר מהישן, והתיבות בלי ``name``: כל תיבה מקבלת את הערך של התיבה שישבה במקום שלה, אחת
    מתרוקנת, ואף ``input`` אינו נורה. שדות השם, שהם ``readonly``, אינם משתנים."""
    state = _come_back(how, browser, playwright_instance, chromium_executable, tmp_path, site, "plain")
    assert state["nav"] == "back_forward"
    assert state["bodies"] == BY_POSITION
    assert state["events"] == [], "הדפדפן ירה אירוע על ערך שהחזיר"
    assert state["titles"] == [f"new title {name}" for name in NEW_ORDER.split(",")]


@pytest.mark.parametrize("how", ["history", "session"], ids=["חזרה אחורה", "שחזור סשן"])
def test_a_uniquely_named_textarea_gets_back_its_own_old_value_and_no_input_event(
        how, browser, playwright_instance, chromium_executable, tmp_path, site):
    """**מה שהתיקון נשען עליו, ומה שהוא משאיר לקוד.** עם ``name`` ייחודי אין ערבוב, גם כשהסדר השתנה: כל תיבה מקבלת את
    הערך **שלה**. אבל זה הערך של העמוד הישן, מעל מה שהעמוד החדש הציב, ובלי ``input`` — ולכן מי שמשווה את התיבה לבסיס
    רואה "עריכה" שלא הייתה."""
    state = _come_back(how, browser, playwright_instance, chromium_executable, tmp_path, site, "named")
    assert state["nav"] == "back_forward"
    assert state["bodies"] == OLD
    assert state["events"] == [], "הדפדפן ירה אירוע על ערך שהחזיר"


@pytest.mark.parametrize("how", ["history", "session"], ids=["חזרה אחורה", "שחזור סשן"])
def test_a_textarea_with_autocomplete_off_gets_nothing_back(
        how, browser, playwright_instance, chromium_executable, tmp_path, site):
    """עם ``autocomplete="off"`` הדפדפן אינו מחזיר לתיבה דבר: היא נשארת עם מה שהעמוד החדש הציב בה. השדות של הפתק אינם
    נושאים אותו (ראו בראש הקובץ) — העובדה נמדדת כדי שתהיה ידועה."""
    state = _come_back(how, browser, playwright_instance, chromium_executable, tmp_path, site, "off")
    assert state["nav"] == "back_forward"
    assert state["bodies"] == NEW
    assert state["events"] == []


def test_a_textarea_added_after_the_page_loaded_gets_nothing_back(browser, site):
    """הדפדפן מחזיר ערכים פעם אחת, כשהעמוד מסיים להיטען. תיבה שנוספת אחר כך — גם בלי ``name`` — נשארת עם מה שהעמוד הציב
    בה. מזה נובע שתיבת התגובה של חלונית שרשור, שנבנית בלחיצה, אינה מקבלת ערך מעמוד קודם."""
    state = _back(browser, site, "late", "history")
    assert state["nav"] == "back_forward"
    assert state["bodies"] == NEW
    assert state["events"] == []


def test_a_plain_reload_gives_no_values_back(browser, site):
    """בקרה: רענון רגיל אינו מחזיר ערכים לתיבות, גם בלי ``name`` — הסכנה היא בחזרה דרך ההיסטוריה ובשחזור לשוניות."""
    state = _back(browser, site, "plain", "reload")
    assert state["nav"] == "reload"
    assert state["bodies"] == NEW
