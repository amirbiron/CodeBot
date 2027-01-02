"""ההודעה "אין חיבור לשרת" בכרומיום: הרכיב, הפתקים בלוח ועל מסמך, ועמודי העריכה וההעלאה.

**מה נבדק, ולמה כאן.** המנהל של הפתקים מחליט מתי ההודעה מופיעה (``tests/sticky-notes-target.test.js``), והפונקציות
הטהורות של הרכיב נבדקות ב-node (``tests/offline-notice.test.js``). מה שרק דפדפן יכול להראות — כאן: שההודעה באמת מוצגת,
איפה היא יושבת מול המלבנים שעל המסך, שהיא זזה בכניסה גם בערכה כהה או מיובאת, שהצבעים שלה זהים בכל ערכה, ששורה ארוכה לא
נחתכת, שהיא לא מזיזה את העורך, ושהיא מוסתרת לגמרי אחרי היציאה.

**איך מנתקים.** בלוח — ``fetch`` מדומה בעמוד, שהמצב שלו (``window.__server``) בשליטת הבדיקה; על מסמך ובעמודי העריכה
וההעלאה — העמוד האמיתי (``render_template``, בלי מסד), והבקשות לשרת עוברות דרך ``route`` של Playwright: חסימה (בקשה שלא
הושלמה) או סטטוס. "אין אינטרנט במכשיר" — ``context.set_offline``. ההודעה מזוהה לפי ``data-testid`` של המצב, ולא לפי הטקסט.

מדולג כשאין Chromium.
"""

from __future__ import annotations

import json
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

from _browser_harness import poll  # noqa: E402
from _css_rules import template_css  # noqa: E402
from test_sticky_note_delete_confirm_browser import IMPORTED_THEMES, _imported_vars, _theme_attrs  # noqa: E402
from test_sticky_note_search_browser import MIME, REPO_ROOT, STATIC_DIR, note  # noqa: E402

from services.shared_theme_service import BUILTIN_THEMES  # noqa: E402

BASE_TEMPLATE = REPO_ROOT / "webapp" / "templates" / "base.html"
NOTICE_CSS = STATIC_DIR / "css" / "offline-notice.css"
TABLET = {"width": 1280, "height": 800}
#: **הטאבלט של המשתמש** — כ-237 פיקסלים מכל צד של הנייר בתצוגת המסמך (``--md-reading-column-max`` הוא 980). ב-1280 נשארים
#: מכל צד 146 בלבד, וההודעה בגרסה הצרה (220) אינה נכנסת בשוליים — אין פינה פנויה, וזו ההתנהגות הנכונה שם.
USER_TABLET = {"width": 1472, "height": 920}
HOST = "ck.test"
ORIGIN = f"https://{HOST}"

#: מה ``data-testid`` אומר — עוגן לפי המצב, כמו ב-``offline-notice.js``.
SERVER, INTERNET, BACK = "offline-notice-server", "offline-notice-internet", "offline-notice-back"

#: מצב ההודעה בעמוד: מוצגת או לא, המצב, הכותרת כפי שהעין רואה אותה (בלי ההכרזה לקורא מסך שבתוך אותו אזור), השורה, המלבן, והגרסה.
STATE_JS = """() => {
  const e = document.querySelector('.ck-offline');
  if (!e) return { exists: false, shown: false };
  const r = e.getBoundingClientRect();
  return { exists: true, shown: !e.hidden && e.classList.contains('on'), hidden: e.hidden,
           testid: e.getAttribute('data-testid'), title: e.querySelector('.ck-offline-title').textContent,
           line: e.querySelector('.ck-offline-line span').textContent,
           rect: { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height },
           narrow: e.classList.contains('is-narrow'), row: e.classList.contains('is-row'),
           bottom: e.classList.contains('is-bottom'), parent: e.parentElement ? e.parentElement.tagName : null,
           // הכניסה והיציאה הן מעבר על ההודעה עצמה; מלבן שנמדד באמצען אינו המקום שלה.
           settled: e.getAnimations().every((a) => a.playState !== 'running') };
}"""

RECT_JS = """(sel) => { const e = document.querySelector(sel); if (!e) return null; const r = e.getBoundingClientRect();
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height }; }"""


def _state(page):
    return page.evaluate(STATE_JS)


def _wait_testid(page, testid, what):
    return poll(page, f"""() => {{ const s = ({STATE_JS})();
                return s.shown && s.settled && s.testid === '{testid}' ? {{ ok: true, ...s }} : s; }}""", what)


def _wait_gone(page, what):
    """ההודעה יצאה **ומוסתרת לגמרי** (``hidden``) — לא רק שקופה."""
    return poll(page, f"() => {{ const s = ({STATE_JS})(); return s.exists && s.hidden ? {{ ok: true, ...s }} : s; }}", what)


def _intersects(a, b):
    return a["left"] < b["right"] and b["left"] < a["right"] and a["top"] < b["bottom"] and b["top"] < a["bottom"]


@pytest.fixture(scope="module")
def browser(chromium_executable):
    with sync_playwright() as pw:
        try:
            b = (pw.chromium.launch(executable_path=chromium_executable) if chromium_executable
                 else pw.chromium.launch())
        except Exception as exc:  # כשל חולף בהרמה, אחרי שהשער כבר אמר שיש דפדפן
            pytest.skip(f"Chromium לא עלה: {exc}")
        try:
            yield b
        finally:
            b.close()


def _serve_static(page, html, *, css_override=None):
    def handle(route):
        path = urlsplit(route.request.url).path
        if path == "/page.html":
            return route.fulfill(status=200, content_type="text/html", body=html)
        if css_override is not None and path == "/css/offline-notice.css":
            return route.fulfill(status=200, content_type="text/css", body=css_override)
        target = (STATIC_DIR / path.lstrip("/")).resolve()
        if not target.is_file() or STATIC_DIR.resolve() not in target.parents:
            return route.fulfill(status=404, body="")
        route.fulfill(status=200, content_type=MIME.get(target.suffix, "text/plain"),
                      body=target.read_text(encoding="utf-8"))
    page.route("**/*", handle)


# ---------------------------------------------------------------------------
# הרכיב לבדו
# ---------------------------------------------------------------------------

def _component_html(theme):
    # **הסדר של ``base.html``:** קובץ הרכיב ב-``extra_css``, ו-``high-contrast.css`` ו-``dark-mode.css`` אחריו. בסדר הפוך מחלקה
    # אחת הייתה גוברת על הכלל של ``dark-mode.css`` בזכות המיקום, והבקרה למטה לא הייתה מסוגלת להיכשל.
    sheets = "\n".join(f'<link rel="stylesheet" href="/css/{n}">' for n in
                       ("offline-notice.css", "high-contrast.css", "dark-mode.css"))
    custom = f"<style>{_imported_vars(theme)}</style>" if theme in IMPORTED_THEMES else ""
    return f"""<!doctype html>
<html dir="rtl" lang="he" {_theme_attrs(theme)}><head><meta charset="utf-8">
<style>{template_css(BASE_TEMPLATE)}</style>
{sheets}
{custom}
<style>body {{ margin: 0; }}</style>
</head><body>
<script src="/js/offline-notice.js"></script>
<div id="obstacle" style="position:fixed; left:0; top:100px; width:400px; height:300px"></div>
<script>
window.__make = (surface, variant) => {{
  const at = {{ position: 'fixed', left: '40px', top: '40px', right: '', bottom: '' }};
  window.__notice = window.CkOfflineNotice.create({{ surface, variant, locate: () => ({{ style: at, bottom: false, key: 'x' }}) }});
  return true;
}};
// בפינה של המסך, מול מלבן תפוס שמתחיל 100 פיקסלים מלמעלה (``#obstacle``).
window.__makeInCorner = () => {{
  const box = () => {{ const r = document.getElementById('obstacle').getBoundingClientRect();
    return [{{ left: r.left, top: r.top, right: r.right, bottom: r.bottom }}]; }};
  window.__notice = window.CkOfflineNotice.create({{ surface: 'note', variant: 'wide', locate: window.CkOfflineNotice.cornerLocator(box) }});
  return true;
}};
</script>
</body></html>"""


def _component_page(browser, theme="dark", *, clock=False, reduced=False, css_override=None):
    ctx = browser.new_context(viewport=TABLET, reduced_motion="reduce" if reduced else "no-preference")
    page = ctx.new_page()
    if clock:
        page.clock.install()
    _serve_static(page, _component_html(theme), css_override=css_override)
    page.goto("http://notes.test/page.html")
    return ctx, page


#: השורה הארוכה ביותר — זו שהגודל המרבי נמדד לפיה בגרסה הצרה.
LONG_LINE = "אפילו האנימציה הזאת עובדת שעות נוספות"


@pytest.mark.parametrize("surface,variant", [("note", "wide"), ("note", "narrow"), ("doc", "row")])
def test_the_long_line_is_never_cut_and_in_the_narrow_variant_wraps_to_two_lines_without_a_jump(browser, surface, variant):
    ctx, page = _component_page(browser, clock=True)
    try:
        page.evaluate("([s, v]) => window.__make(s, v)", [surface, variant])
        index = page.evaluate("([s, line]) => window.CkOfflineNotice.linesFor(s, 'server').indexOf(line)", [surface, LONG_LINE])
        assert index > 0
        page.evaluate("() => window.__notice.offline()")
        assert _state(page)["testid"] == SERVER
        start = page.evaluate("() => document.querySelector('.ck-offline-line').getBoundingClientRect().height")
        page.clock.run_for(index * 2400 + 10)
        assert _state(page)["line"] == LONG_LINE
        # הגובה עובר במעבר, ולא קופץ: מיד אחרי ההחלפה הוא עוד באמצע הדרך.
        mid = page.evaluate("() => document.querySelector('.ck-offline-line').getBoundingClientRect().height")
        page.wait_for_timeout(600)
        m = page.evaluate("""() => { const box = document.querySelector('.ck-offline-line'), span = box.firstElementChild;
          const root = document.querySelector('.ck-offline');
          return { box: box.getBoundingClientRect().height, span: span.getBoundingClientRect().height,
                   spanScroll: span.scrollWidth, spanClient: span.clientWidth,
                   textRight: span.getBoundingClientRect().right, rootRight: root.getBoundingClientRect().right,
                   textLeft: span.getBoundingClientRect().left, rootLeft: root.getBoundingClientRect().left,
                   lineHeight: parseFloat(getComputedStyle(span).lineHeight) }; }""")
        assert m["spanScroll"] <= m["spanClient"] + 1, f"השורה נחתכת: {m}"
        assert m["textLeft"] >= m["rootLeft"] and m["textRight"] <= m["rootRight"], f"השורה חורגת מההודעה: {m}"
        assert m["box"] >= m["span"] - 0.5, f"הגובה של השורה קטן מהטקסט — מה שמעבר נחתך: {m}"
        # **כמה שורות — תלוי בגופן.** באתר הגופן הוא Heebo (``heebo.css`` ב-``base.html``), והוא יכול לא להיטען, והגופן
        # החלופי רחב ממנו: בגרסה הרחבה השורה הזו נכנסת בשורה אחת ב-Heebo ויורדת לשתיים בחלופי. לכן כאן נבדק מה שנכון בכל
        # גופן — שום דבר לא נחתך; הגודל המרבי נמדד מה-CSS בזמן ריצה (``maxSize``), ולכן הוא נכון גם כשהשורה יורדת.
        if variant == "narrow":
            assert round(m["span"] / m["lineHeight"]) == 2, f"בגרסה הצרה השורה הארוכה יורדת לשתיים: {m}"
            assert start < mid < m["box"], f"הגובה קפץ במקום לעבור: {start} ← {mid} ← {m['box']}"
        if variant == "row":
            assert round(m["span"] / m["lineHeight"]) == 1, f"בשורה אחת — הכול בשורה אחת: {m}"
    finally:
        ctx.close()


def test_a_long_disconnect_ends_on_the_last_line(browser):
    ctx, page = _component_page(browser, clock=True)
    try:
        page.evaluate("() => window.__make('note', 'wide')")
        page.evaluate("() => window.__notice.offline()")
        page.clock.run_for(10 * 60 * 1000)
        last = page.evaluate("() => { const l = window.CkOfflineNotice.linesFor('note', 'server'); return l[l.length - 1]; }")
        assert _state(page)["line"] == last
    finally:
        ctx.close()


def test_after_back_the_notice_leaves_and_is_fully_hidden_and_a_new_drop_cancels_the_exit(browser):
    ctx, page = _component_page(browser)
    try:
        page.evaluate("() => window.__make('note', 'wide')")
        page.evaluate("() => window.__notice.offline()")
        _wait_testid(page, SERVER, "ההודעה מוצגת")
        page.evaluate("() => window.__notice.reconnected()")
        s = _wait_testid(page, BACK, "מחובר שוב")
        assert s["title"] == "מחובר שוב" and s["line"] == "הפתק נשמר"
        # החיבור נפל שוב בזמן "מחובר שוב": היציאה מתבטלת, ומתחילים מהשורה הראשונה.
        page.evaluate("() => window.__notice.offline()")
        s = _wait_testid(page, SERVER, "ניתוק חדש")
        assert s["line"] == "מה שכתבת יישמר לבד תכף"
        page.wait_for_timeout(3300)
        assert _state(page)["shown"], "היציאה של 'מחובר שוב' הקודם בוטלה"
        page.evaluate("() => window.__notice.reconnected()")
        _wait_testid(page, BACK, "מחובר שוב")
        s = _wait_gone(page, "אחרי 2.8 שניות ההודעה יוצאת ומוסתרת")
        assert s["hidden"] is True
        # מוסתרת לגמרי: אינה בעץ הנגישות, ולא רק שקופה.
        assert page.evaluate("() => getComputedStyle(document.querySelector('.ck-offline')).display") == "none"
    finally:
        ctx.close()


def _sample_entry(page):
    """המיקום האנכי של ההודעה שוב ושוב במהלך הכניסה — כמה ערכים שונים נצפו."""
    page.evaluate("() => window.__make('note', 'wide')")
    return page.evaluate("""async () => {
      window.__notice.offline();
      const seen = new Set();
      const t0 = performance.now();
      while (performance.now() - t0 < 300) {
        seen.add(Math.round(document.querySelector('.ck-offline').getBoundingClientRect().top));
        await new Promise((r) => requestAnimationFrame(r));
      }
      return [...seen];
    }""")


@pytest.mark.parametrize("theme", ["dark", "cobalt"])
def test_the_entry_really_moves_in_a_dark_and_an_imported_theme(browser, theme):
    """``dark-mode.css`` נותן ``transition`` לכל אלמנט בערכות הכהות והמיובאות; המחלקה הכפולה גוברת עליו."""
    ctx, page = _component_page(browser, theme)
    try:
        tops = _sample_entry(page)
        assert len(tops) > 3, f"ההודעה הופיעה במקום, בלי תנועה: {tops}"
    finally:
        ctx.close()


def test_with_a_single_class_the_dark_theme_rule_kills_the_entry(browser):
    """בקרה: הבדיקה שמעל מסוגלת להיכשל — בלי המחלקה הכפולה, הכלל של ``dark-mode.css`` דורס את המעבר."""
    css = NOTICE_CSS.read_text(encoding="utf-8").replace(".ck-offline.ck-offline", ".ck-offline")
    ctx, page = _component_page(browser, "cobalt", css_override=css)
    try:
        tops = _sample_entry(page)
        assert len(tops) == 1, f"ציפיתי שבלי המחלקה הכפולה לא תהיה תנועה: {tops}"
    finally:
        ctx.close()


COLOURS_JS = """() => {
  const e = document.querySelector('.ck-offline'), cs = getComputedStyle(e);
  const strong = getComputedStyle(e.querySelector('strong')), line = getComputedStyle(e.querySelector('.ck-offline-line'));
  return { bg: cs.backgroundColor, border: cs.borderTopColor, borderStyle: cs.borderTopStyle, text: cs.color,
           title: strong.color, line: line.color };
}"""


def _colours(browser, theme, *, reduced=False, back=False):
    ctx, page = _component_page(browser, theme, reduced=reduced)
    try:
        page.evaluate("() => window.__make('note', 'wide')")
        page.evaluate("() => window.__notice.offline()")
        if back:
            page.evaluate("() => window.__notice.reconnected()")
        # הצבעים נקראים אחרי שכל מעבר הסתיים — ``dark-mode.css`` מעביר צבעים בערכות הכהות.
        page.wait_for_timeout(700)
        return page.evaluate(COLOURS_JS)
    finally:
        ctx.close()


def test_the_colours_are_the_same_in_every_theme_and_with_reduced_motion(browser):
    themes = [t["id"] for t in BUILTIN_THEMES] + list(IMPORTED_THEMES)
    assert "high-contrast" in themes and "cobalt" in themes, themes
    expected = {"bg": "rgb(20, 26, 46)", "border": "rgb(61, 79, 115)", "borderStyle": "dashed",
                "text": "rgb(195, 205, 228)", "title": "rgb(195, 205, 228)", "line": "rgb(151, 165, 198)"}
    for theme in themes:
        assert _colours(browser, theme) == expected, theme
    assert _colours(browser, "dark", reduced=True) == expected, "הפחתת תנועה"
    back = _colours(browser, "cobalt", back=True)
    assert back["borderStyle"] == "solid" and back["line"] == "rgb(46, 204, 113)", back


def test_with_reduced_motion_nothing_moves(browser):
    ctx, page = _component_page(browser, "dark", reduced=True)
    try:
        tops = _sample_entry(page)
        assert len(tops) == 1, tops
        assert page.evaluate("() => getComputedStyle(document.querySelector('.ck-offline')).transitionDuration") == "0s"
    finally:
        ctx.close()


def test_a_screen_reader_hears_the_title_and_what_to_do_but_not_the_rotating_lines(browser):
    """אזור הסטטוס מכריז על הכותרת ועל שורות הפתיחה (מה לעשות), ועל "מחובר שוב" עם מה שמתחתיו. השורה שמתחלפת — לא: הכרזה
    כל 2.4 שניות הייתה מציפה. נבדק בעץ הנגישות של כרומיום (``aria_snapshot``), כמו שקורא מסך רואה אותו."""
    ctx, page = _component_page(browser, clock=True)
    try:
        page.evaluate("() => window.__make('note', 'wide')")
        page.evaluate("() => window.__notice.offline()")
        page.clock.run_for(5 * 2400 + 10)
        visible = _state(page)["line"]
        assert visible not in ("מה שכתבת יישמר לבד תכף", "רק לא לסגור את העמוד בינתיים"), visible
        tree = page.locator(".ck-offline").aria_snapshot()
        assert "אין חיבור לשרת" in tree and "מה שכתבת יישמר לבד תכף" in tree and "רק לא לסגור את העמוד בינתיים" in tree, tree
        assert visible not in tree, f"השורה שמתחלפת אינה מוכרזת: {tree}"
        assert tree.count("אין חיבור לשרת") == 1, f"הכותרת פעם אחת, לא פעמיים: {tree}"
        assert page.get_by_role("status").count() == 1
        page.evaluate("() => window.__notice.reconnected()")
        tree = page.locator(".ck-offline").aria_snapshot()
        assert "מחובר שוב" in tree and "הפתק נשמר" in tree, tree
        # והכותרת שנראית לא השתנתה: ההכרזה מוסתרת מהעין.
        assert page.evaluate("() => document.querySelector('.ck-offline strong').getBoundingClientRect().height") < 30
    finally:
        ctx.close()


def test_after_fonts_finish_loading_the_size_is_measured_again(browser):
    """``maxSize`` נמדד פעם אחת; גופן שמגיע אחר כך (Heebo, ``display=swap``) משנה את המידות. ``loadingdone`` מבטל את המדידה, וההודעה
    נבדקת שוב. כאן הטקסט מוגדל ב-CSS אחרי המדידה הראשונה, ו-``loadingdone`` נשלח כמו שהדפדפן שולח אותו: בגובה החדש ההודעה כבר
    לא נכנסת מעל המלבן התפוס בשמאל למעלה, ועוברת לימין."""
    ctx, page = _component_page(browser)
    try:
        page.evaluate("() => window.__makeInCorner()")
        page.evaluate("() => window.__notice.offline()")
        first = _wait_testid(page, SERVER, "ההודעה בשמאל למעלה")
        assert first["rect"]["left"] == 12, first["rect"]
        page.evaluate("""() => { const s = document.createElement('style');
          s.textContent = '.ck-offline .ck-offline-line { font-size: 40px; line-height: 48px; height: auto !important; }';
          document.head.appendChild(s); document.fonts.dispatchEvent(new Event('loadingdone')); }""")
        moved = poll(page, f"() => {{ const s = ({STATE_JS})(); return s.rect.left > 600 ? {{ ok: true, ...s }} : s; }}",
                     "הגודל נמדד מחדש, וההודעה עברה לפינה שבה היא נכנסת")
        obstacle = page.evaluate(RECT_JS, "#obstacle")
        assert not _intersects(moved["rect"], obstacle), (moved["rect"], obstacle)
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# פתקים בלוח
# ---------------------------------------------------------------------------

#: ``fetch`` בשליטת הבדיקה: ``__server`` — ``up``, ``down`` (בקשה שלא הושלמה), או סטטוס. בלי אינטרנט במכשיר — כמו בדפדפן.
BOARD_FETCH = """
window.__server = 'up';
window.__NOTES = window.__NOTES || [];
window.fetch = async (url, opts) => {
  const method = (opts && opts.method) || 'GET';
  if (!navigator.onLine) throw new TypeError('Failed to fetch');
  if (method === 'GET') return { ok: true, status: 200, json: async () => ({ ok: true, notes: window.__NOTES }) };
  if (window.__server === 'down') throw new TypeError('Failed to fetch');
  if (window.__server !== 'up') {
    const status = Number(window.__server);
    return { ok: false, status, json: async () => ({ ok: false }) };
  }
  return { ok: true, status: 200, json: async () => ({ ok: true, updated_at: new Date().toISOString() }) };
};
"""


def _board_html(notes, theme="dark"):
    sheets = "\n".join(f'<link rel="stylesheet" href="/css/{n}">' for n in
                       ("sticky-md-render.css", "sticky-notes.css", "offline-notice.css", "high-contrast.css", "dark-mode.css"))
    scripts = "\n".join(f'<script src="/js/{s}"></script>' for s in (
        "admonition-icons.js", "utils/file-name.js", "utils/rtl-code.js", "utils/animations.js", "utils/text-highlight.js",
        "sticky-md-render.js", "utils/note-paper.js", "offline-notice.js", "sticky-notes.js"))
    return f"""<!doctype html>
<html dir="rtl" lang="he" data-theme="{theme}"><head><meta charset="utf-8">
<style>{template_css(BASE_TEMPLATE)}</style>
{sheets}
<style>body {{ margin: 0; }}</style>
</head><body>
<div id="boardSurface" style="position:relative; height:800px"></div>
<script>window.__NOTES = {json.dumps(notes, ensure_ascii=False)};{BOARD_FETCH}</script>
{scripts}
<script>window.__mgr = new window.StickyNotesManager({{ board: 'b1', container: document.getElementById('boardSurface'), anchorHost: null }});</script>
</body></html>"""


class Board:
    def __init__(self, browser, notes):
        self.ctx = browser.new_context(viewport=TABLET)
        self.page = self.ctx.new_page()
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        _serve_static(self.page, _board_html(notes))
        self.page.goto("http://notes.test/page.html")
        for n in notes:
            self.page.wait_for_function(
                """(id) => { const n = document.querySelector(`.sticky-note[data-note-id="${id}"]`);
                  return !!n && n.getAnimations().every(a => a.playState === 'finished'); }""", arg=n["id"])

    def server(self, mode):
        self.page.evaluate("(m) => { window.__server = m; }", mode)

    def type_into(self, nid, text):
        sel = f'.sticky-note[data-note-id="{nid}"] .sticky-note-content'
        self.page.evaluate("""([sel, text]) => { const t = document.querySelector(sel); t.focus();
          t.value = t.value + text; t.dispatchEvent(new Event('input', { bubbles: true })); }""", [sel, text])

    def blur(self):
        self.page.evaluate("() => document.activeElement && document.activeElement.blur()")

    def note_rect(self, nid):
        return self.page.evaluate(RECT_JS, f'.sticky-note[data-note-id="{nid}"]')

    def red_frame(self, nid):
        return self.page.evaluate("(id) => document.querySelector(`.sticky-note[data-note-id=\"${id}\"]`).classList.contains('has-save-error')", nid)

    def close(self):
        # ההקשר נסגר קודם, ורק אז שגיאות העמוד נבדקות: כשל כאן לא משאיר הקשר פתוח, והשגיאות עדיין בהודעה.
        self.ctx.close()
        assert self.errors == [], self.errors


def test_typing_while_disconnected_shows_the_notice_until_the_note_is_saved(browser):
    b = Board(browser, [note("a", "שלום", x=420, y=330, w=300, h=220)])
    try:
        b.server("down")
        b.type_into("a", " עולם")
        s = _wait_testid(b.page, SERVER, "ההודעה מופיעה")
        assert s["title"] == "אין חיבור לשרת" and s["line"] == "מה שכתבת יישמר לבד תכף"
        assert s["rect"]["left"] == 12 and s["rect"]["top"] == 12, f"שמאל למעלה: {s['rect']}"
        assert not s["narrow"] and s["rect"]["width"] == 294
        assert s["parent"] == "BODY", "תלויה מחוץ למשטח"
        # יציאה מהעריכה שולחת שמירה שנכשלת גם היא — וההודעה נשארת.
        b.blur()
        b.page.wait_for_timeout(1500)
        assert _state(b.page)["shown"], "נשארת אחרי יציאה מהעריכה"
        assert b.red_frame("a")
        b.server("up")
        s = _wait_testid(b.page, BACK, "השמירה האוטומטית עברה — מחובר שוב")
        assert s["line"] == "הפתק נשמר"
        _wait_gone(b.page, "ויוצאת")
        assert not b.red_frame("a")
    finally:
        b.close()


def test_no_notice_without_an_unsaved_edit_and_a_drag_gets_only_the_red_frame(browser):
    b = Board(browser, [note("a", "שלום", x=420, y=330, w=300, h=220)])
    try:
        b.server("down")
        # עריכה בלי שינוי.
        b.page.focus('.sticky-note[data-note-id="a"] .sticky-note-content')
        b.blur()
        # גרירה בזמן ניתוק.
        handle = b.page.evaluate(RECT_JS, '.sticky-note[data-note-id="a"] .sticky-note-drag')
        x, y = handle["left"] + 20, handle["top"] + handle["height"] / 2
        b.page.mouse.move(x, y)
        b.page.mouse.down()
        b.page.mouse.move(x - 60, y + 40, steps=6)
        b.page.mouse.up()
        poll(b.page, "() => document.querySelector('.sticky-note[data-note-id=\"a\"]').classList.contains('has-save-error')",
             "הגרירה נכשלה ומסומנת")
        b.page.wait_for_timeout(1000)
        assert not _state(b.page)["shown"], _state(b.page)
    finally:
        b.close()


def test_a_note_too_long_while_the_server_works_gets_only_the_red_frame(browser):
    b = Board(browser, [note("a", "שלום", x=420, y=330, w=300, h=220)])
    try:
        b.server("400")
        b.type_into("a", " עוד")
        poll(b.page, "() => document.querySelector('.sticky-note[data-note-id=\"a\"]').classList.contains('has-save-error')",
             "השרת דחה — מסגרת אדומה")
        b.page.wait_for_timeout(800)
        assert not _state(b.page)["shown"]
    finally:
        b.close()


def test_a_crowded_board_shows_no_notice_and_covers_no_note(browser):
    # שלוש פינות מכוסות בפתקים, והרביעית (שמאל למטה) בכפתור הפתק החדש.
    notes = [note("tl", "א", x=0, y=0, w=330, h=110), note("tr", "ב", x=950, y=0, w=330, h=110),
             note("br", "ג", x=950, y=690, w=330, h=110), note("mid", "שלום", x=480, y=330, w=300, h=200)]
    b = Board(browser, notes)
    try:
        fab = b.page.evaluate(RECT_JS, ".sticky-note-fab")
        assert fab and fab["left"] < 306 and fab["bottom"] > 728, f"הכפתור תופס את הפינה השמאלית התחתונה: {fab}"
        b.server("down")
        b.type_into("mid", " עולם")
        poll(b.page, "() => document.querySelector('.sticky-note[data-note-id=\"mid\"]').classList.contains('has-save-error')",
             "השמירה נכשלה")
        b.page.wait_for_timeout(800)
        s = _state(b.page)
        assert s["exists"] and not s["shown"], f"אין פינה פנויה — לא מציגים: {s}"
    finally:
        b.close()


def test_a_note_dragged_into_the_corner_moves_the_notice_and_it_stays_where_it_moved(browser):
    b = Board(browser, [note("a", "שלום", x=420, y=330, w=300, h=220), note("b", "נגרר", x=700, y=500, w=260, h=150)])
    try:
        b.server("down")
        b.type_into("a", " עולם")
        _wait_testid(b.page, SERVER, "ההודעה בשמאל למעלה")
        handle = b.page.evaluate(RECT_JS, '.sticky-note[data-note-id="b"] .sticky-note-drag')
        x, y = handle["left"] + 20, handle["top"] + handle["height"] / 2
        b.page.mouse.move(x, y)
        b.page.mouse.down()
        b.page.mouse.move(40, 30, steps=12)
        # כבר בזמן הגרירה — לא רק בסופה.
        moved = poll(b.page, f"() => {{ const s = ({STATE_JS})(); return s.rect.left > 900 ? {{ ok: true, ...s }} : s; }}",
                     "הפתק כיסה את הפינה — ההודעה עברה לימין למעלה")
        b.page.mouse.up()
        assert moved["rect"]["top"] == 12, moved["rect"]
        assert not _intersects(moved["rect"], b.note_rect("b"))
        # הפתק נגרר הלאה — הפינה העדיפה התפנתה, וההודעה נשארת איפה שהיא (יציבות).
        handle = b.page.evaluate(RECT_JS, '.sticky-note[data-note-id="b"] .sticky-note-drag')
        b.page.mouse.move(handle["left"] + 20, handle["top"] + handle["height"] / 2)
        b.page.mouse.down()
        b.page.mouse.move(600, 600, steps=8)
        b.page.mouse.up()
        b.page.wait_for_timeout(500)
        assert _state(b.page)["rect"]["left"] > 900, "לא חוזרת לשמאל רק כי התפנה"
    finally:
        b.close()


def test_with_the_device_offline_the_title_says_internet_and_only_the_lead_lines_run(browser):
    b = Board(browser, [note("a", "שלום", x=420, y=330, w=300, h=220)])
    try:
        b.ctx.set_offline(True)
        b.type_into("a", " עולם")
        s = _wait_testid(b.page, INTERNET, "אין אינטרנט במכשיר")
        assert s["title"] == "אין חיבור לאינטרנט"
        b.page.wait_for_timeout(5200)
        assert _state(b.page)["line"] == "רק לא לסגור את העמוד בינתיים", "השורות של הדיפלוי לא מוצגות"
        b.ctx.set_offline(False)
        _wait_testid(b.page, BACK, "האינטרנט חזר, והשמירה עברה")
    finally:
        b.close()


# ---------------------------------------------------------------------------
# עמודים אמיתיים: מסמך, עריכה והעלאה
# ---------------------------------------------------------------------------

MARKDOWN = "# מסמך\n\n" + "\n\n".join(f"## פרק {i}\n\n" + "שורה של טקסט במסמך. " * 30 for i in range(12))
CODE = "# כותרת\n\n" + "\n\n".join(f"line {i} of the document" for i in range(60))


def _render(wa, kind):
    from flask import render_template, session

    user = {"id": 1, "first_name": "x", "username": "x"}
    with wa.app.test_request_context("/"):
        session["user_id"] = 1
        session["user_data"] = user
        if kind == "md":
            return render_template("md_preview.html", user=user, file={"id": "1", "file_name": "doc.md", "language": "markdown"},
                                   md_code=MARKDOWN, bot_username="x", can_save_shared=False, is_admin=False)
        if kind == "edit":
            file = {"id": "1", "file_name": "notes.md", "language": "markdown", "description": "", "tags": [],
                    "is_large": False, "source_url": ""}
            return render_template("edit_file.html", user=user, file=file, code_value=CODE, languages=["python", "markdown"],
                                   existing_images=[], error=None, success=None)
        return render_template("upload.html", user=user, languages=["python", "markdown"], existing_images=[], error=None,
                               success=None, code_value="")


@pytest.fixture(scope="module")
def real_pages(browser):
    import webapp.app as wa

    def _no_db(*args, **kwargs):
        raise RuntimeError("no database in this test")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(wa, "get_db", _no_db)
        pages = {kind: _render(wa, kind) for kind in ("md", "edit", "upload")}
        client = wa.app.test_client()

        def open_page(kind, *, notes=None, viewport=TABLET, hold=()):
            """``hold`` — נתיבים שהבקשה שלהם נעצרת עד ``state["held"][path].fallback()`` (טעינה איטית של סקריפט)."""
            state = {"health": 200, "save": "up", "health_requests": 0, "held": {}}
            ctx = browser.new_context(viewport=viewport, device_scale_factor=1)

            def handle(route):
                u = urlsplit(route.request.url)
                if u.hostname != HOST:
                    return route.abort()
                if u.path in hold and u.path not in state["held"]:
                    state["held"][u.path] = route
                    return None
                if u.path == f"/{kind}":
                    return route.fulfill(status=200, body=pages[kind], content_type="text/html; charset=utf-8")
                if u.path == "/healthz":
                    state["health_requests"] += 1
                    if state["health"] == "down":
                        return route.abort("connectionreset")
                    return route.fulfill(status=state["health"], body="{}", content_type="application/json")
                if u.path.startswith("/api/sticky-notes"):
                    method = route.request.method
                    if method == "GET" and u.path == "/api/sticky-notes/1":
                        return route.fulfill(status=200, content_type="application/json",
                                             body=json.dumps({"ok": True, "notes": notes or []}))
                    if method in ("PUT", "POST"):
                        if state["save"] == "down":
                            return route.abort("connectionreset")
                        return route.fulfill(status=200, content_type="application/json",
                                             body=json.dumps({"ok": True, "updated_at": "2026-12-19T00:00:00Z"}))
                    return route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True}))
                r = client.get(u.path + (f"?{u.query}" if u.query else ""))
                route.fulfill(status=r.status_code, body=r.data,
                              headers={k: v for k, v in r.headers.items() if k.lower() == "content-type"})

            ctx.route("**/*", handle)
            page = ctx.new_page()
            page.goto(f"{ORIGIN}/{kind}", wait_until="commit" if hold else "load")
            return ctx, page, state

        yield open_page


# -- פתק על מסמך --

def test_on_a_document_the_notice_sits_in_the_margin_clear_of_the_text_and_the_toc_button(real_pages):
    file_note = {"id": "n1", "file_id": "1", "content": "פתק", "title": "", "anchor_id": "__floating__",
                 "position": {"x": 520, "y": 260}, "size": {"width": 260, "height": 180}, "color": "yellow"}
    ctx, page, state = real_pages("md", notes=[file_note], viewport=USER_TABLET)
    try:
        poll(page, "() => !!document.querySelector('#md-content h2') && !!document.querySelector('.sticky-note[data-note-id=\"n1\"]')",
             "המסמך והפתק מרונדרים")
        # הנאבבר מחוץ לתצוגה — כך הפינה השמאלית העליונה פנויה, והבדיקה היא של השוליים ושל כפתור תוכן העניינים. בעמוד הזה
        # הגולל הוא ``body`` ולא החלון (נמדד: ``scrollHeight`` של המסמך שווה לגובה החלון).
        page.evaluate("() => document.body.scrollBy({ top: 600, behavior: 'instant' })")
        page.wait_for_timeout(300)
        assert page.evaluate(RECT_JS, ".navbar")["bottom"] <= 0, "הנאבבר יצא מהתצוגה"
        state["save"] = "down"
        page.evaluate("""() => { const t = document.querySelector('.sticky-note[data-note-id="n1"] .sticky-note-content');
          t.focus(); t.value = t.value + ' ועוד'; t.dispatchEvent(new Event('input', { bubbles: true })); }""")
        s = _wait_testid(page, SERVER, "ההודעה מופיעה על המסמך")
        assert s["narrow"] and s["rect"]["width"] == 220, s
        assert s["rect"]["left"] == 12 and s["rect"]["top"] == 12, f"שמאל למעלה, בשוליים: {s['rect']}"
        content = page.evaluate(RECT_JS, "#md-content")
        assert not _intersects(s["rect"], content), f"נוגעת בטקסט: {s['rect']} / {content}"
        for sel in (".md-toc", ".md-toc-mini-btn", ".bookmarks-toggle-btn", ".sticky-note-fab"):
            r = page.evaluate(RECT_JS, sel)
            if r and r["width"] > 0:
                assert not _intersects(s["rect"], r), f"{sel}: {r} / {s['rect']}"
        # הגודל המרבי — שתי שורות בגרסה הצרה — עדיין לא מגיע לתוכן העניינים, שמתחיל ב-``top: 100px``.
        toc_top = min(r["top"] for r in (page.evaluate(RECT_JS, sel) for sel in (".md-toc", ".md-toc-mini-btn"))
                      if r and r["width"] > 0)
        tallest = page.evaluate("""(line) => { const e = document.querySelector('.ck-offline'), span = e.querySelector('.ck-offline-line span');
          const box = span.parentElement, keep = [span.textContent, box.style.height];
          span.textContent = line; box.style.height = 'auto'; const h = e.getBoundingClientRect().height;
          span.textContent = keep[0]; box.style.height = keep[1]; return h; }""", LONG_LINE)
        assert s["rect"]["top"] + tallest <= toc_top, f"בשתי שורות ({tallest}) היא נוגעת בתוכן העניינים ({toc_top})"
        # גלילה כשההודעה מוצגת: היא צמודה למסך.
        before = s["rect"]
        page.evaluate("() => document.body.scrollBy({ top: 400, behavior: 'instant' })")
        page.wait_for_timeout(300)
        assert _state(page)["rect"] == before
    finally:
        ctx.close()


# -- עמודי העריכה וההעלאה --

def _type_in_editor(page, text):
    """הקלדה בעורך שעלה — CodeMirror, או העורך הפשוט כשהוא הנבחר."""
    target = ".cm-content" if page.query_selector(".cm-content") else "#codeTextarea"
    page.click(target)
    page.keyboard.type(text)


#: **מיקום במסמך, ולא בחלון** — בעמודים של ``base.html`` הגולל הוא ``body`` (החלון אינו נגלל), ולחיצה בעורך גוללת אותו.
DOC_TOP_JS = """(sel) => document.querySelector(sel).getBoundingClientRect().top
  + document.body.scrollTop + document.documentElement.scrollTop"""


def _editor_top(page):
    return page.evaluate(DOC_TOP_JS, ".cm-editor")


def test_edit_page_without_a_change_does_not_ask_the_server_and_shows_nothing(real_pages):
    ctx, page, state = real_pages("edit")
    try:
        page.wait_for_selector(".cm-editor", timeout=30000)
        state["health"] = "down"
        page.wait_for_timeout(3500)
        assert state["health_requests"] == 0, "בלי שינוי אין בדיקת חיבור בכלל"
        assert not _state(page)["shown"]
    finally:
        ctx.close()


def test_edit_page_change_while_disconnected_then_back(real_pages):
    ctx, page, state = real_pages("edit")
    try:
        page.wait_for_selector(".cm-editor", timeout=30000)
        page.wait_for_timeout(2700)  # מנהל הטופס עולה, ואיתו הבסיס של "כמו בשרת"
        top = _editor_top(page)
        state["health"] = "down"
        _type_in_editor(page, "x")
        s = _wait_testid(page, SERVER, "שינוי + ניתוק — ההודעה מופיעה")
        assert s["row"] and s["line"] == "עוד לא ללחוץ על ״שמור״"
        assert _editor_top(page) == top, "ההודעה צפה — העורך לא זז"
        # המקום הראשון: הצד השמאלי של הסרגל של Live Preview, כולו על המסך.
        bar = page.evaluate(RECT_JS, ".split-toolbar")
        controls = page.evaluate(RECT_JS, ".split-toolbar-controls")
        assert bar["left"] <= s["rect"]["left"] and s["rect"]["right"] < controls["left"], (s["rect"], bar, controls)
        assert bar["top"] <= s["rect"]["top"] and s["rect"]["bottom"] <= bar["bottom"], (s["rect"], bar)
        assert s["rect"]["left"] - bar["left"] < 30, "צמודה לשמאל"
        state["health"] = 200
        s = _wait_testid(page, BACK, "החיבור חזר — אפשר לשמור")
        assert s["line"] == "אפשר לשמור"
        _wait_gone(page, "ויוצאת")
    finally:
        ctx.close()


def test_edit_page_reverting_the_change_takes_the_notice_down(real_pages):
    ctx, page, state = real_pages("edit")
    try:
        page.wait_for_selector(".cm-editor", timeout=30000)
        page.wait_for_timeout(2700)
        state["health"] = "down"
        _type_in_editor(page, "x")
        _wait_testid(page, SERVER, "ההודעה מופיעה")
        page.keyboard.press("Backspace")
        _wait_gone(page, "השינוי בוטל — אין מה לשמור")
        # והבדיקה מול השרת נעצרת, ולא רק ההודעה יורדת: בזמן ניתוק היא שואלת כל 3 שניות (``CHECK_OFFLINE_MS``).
        asked = state["health_requests"]
        page.wait_for_timeout(4000)
        assert state["health_requests"] == asked, f"ממשיכה לשאול אחרי שהשינוי בוטל: {asked} ← {state['health_requests']}"
    finally:
        ctx.close()


def test_edit_page_typing_before_the_page_finished_loading_is_a_change(real_pages):
    """הבסיס של "כמו בשרת" הוא מה שהתבנית רינדרה (``loadedFormState``), ולא מה שבטופס כשהעמוד סיים לעלות. כאן מנהל הטופס נטען
    לאט (הבקשה שלו מוחזקת), והמשתמש מקליד בעורך הפשוט בינתיים — עד התיקון מה שהקליד נבלע בבסיס, ושום הודעה לא הופיעה."""
    ff = "/static/js/file-form-manager.js"
    ctx, page, state = real_pages("edit", hold=(ff,))
    try:
        poll(page, "() => !!document.querySelector('#codeTextarea') ? true : 'עוד אין שדה קוד'", "שדה הקוד נבנה")
        page.wait_for_timeout(300)
        assert ff in state["held"], "מנהל הטופס עוד לא נטען"
        page.evaluate("""() => { const t = document.querySelector('#codeTextarea'); t.focus();
          t.value = t.value + '\\nהוקלד לפני שהעמוד עלה'; }""")
        state["health"] = "down"
        state["held"][ff].fallback()
        s = _wait_testid(page, SERVER, "מה שהוקלד לפני העלייה הוא שינוי — ההודעה מופיעה")
        assert s["row"]
    finally:
        ctx.close()


def _scroll_past(page, selector):
    """גלילה של ``body`` (הגולל בעמודים האלה) עד שהאלמנט כולו מעל המסך."""
    page.evaluate("(sel) => { const r = document.querySelector(sel).getBoundingClientRect(); document.body.scrollBy({ top: r.bottom + 2, behavior: 'instant' }); }",
                  selector)
    page.wait_for_timeout(400)


def _scroll_to(page, selector, block):
    page.evaluate("([sel, block]) => document.querySelector(sel).scrollIntoView({ block, behavior: 'instant' })", [selector, block])
    page.wait_for_timeout(400)


#: איפה ההודעה עכשיו: ``'live-preview'``, ``'editor-row'``, ``'save'`` או ``None`` (לא מוצגת) — לפי המלבן שלה מול שלושת המקומות.
WHERE_JS = """() => {
  const e = document.querySelector('.ck-offline');
  if (!e || e.hidden || !e.classList.contains('on') || e.getAnimations().some((a) => a.playState === 'running')) return 'moving';
  const n = e.getBoundingClientRect();
  const inside = (sel) => { const el = document.querySelector(sel); if (!el) return false; const r = el.getBoundingClientRect();
    return n.top >= r.top - 20 && n.bottom <= r.bottom + 20 && n.left >= r.left && n.right <= r.right; };
  if (inside('.split-toolbar')) return 'live-preview';
  if (inside('.editor-switcher-row')) return 'editor-row';
  if (inside('.save-actions')) return 'save';
  return 'elsewhere';
}"""

#: **המקום שצריך להיות**, לפי מה שנראה: הראשון מהשלושה שנראה כולו על המסך ויש בו רוחב. "יש בו רוחב" נמדד כאן בנפרד
#: מהקוד — הקטע הפנוי הגדול ביותר בשורה, מול רוחב ההודעה.
EXPECTED_JS = """() => {
  const vh = window.visualViewport ? window.visualViewport.height : innerHeight;
  const visible = (el) => { const r = el.getBoundingClientRect(); return r.height > 0 && r.top >= 0 && r.bottom <= vh; };
  const width = 384 + 16;
  const freeIn = (box, blocks) => { let x = box.left, best = 0;
    for (const b of blocks.sort((a, c) => a.left - c.left)) { best = Math.max(best, b.left - x); x = Math.max(x, b.right); }
    return Math.max(best, box.right - x); };
  const rects = (els) => els.map((e) => e.getBoundingClientRect()).filter((r) => r.width > 0 && r.height > 0);
  const bar = document.querySelector('.split-toolbar');
  if (bar && visible(bar) && freeIn(bar.getBoundingClientRect(), rects([...bar.children])) >= width) return 'live-preview';
  // ההודעה יושבת ליד "עורך פשוט", ולכן רק מי שבאותה שורה על המסך תופס לה מקום: בחצי רוחב הכפתורים יורדים לשתי שורות.
  const row = document.querySelector('.editor-switcher-row');
  const beside = row && (row.querySelector('.btn-switch-editor') || row).getBoundingClientRect();
  if (row && visible(row) && freeIn(row.getBoundingClientRect(),
      rects([...row.querySelectorAll('button, .md-toolbar-group, .code-tools-group, .editor-info-primary')])
        .filter((r) => r.top < beside.bottom && r.bottom > beside.top)) >= width) return 'editor-row';
  const save = document.querySelector('.save-actions');
  if (save && visible(save) && freeIn(save.getBoundingClientRect(), rects([...save.children])) >= width) return 'save';
  return null;
}"""


def _assert_placed_where_expected(page, what):
    expected = page.evaluate(EXPECTED_JS)
    if expected is None:
        poll(page, f"() => {{ const s = ({STATE_JS})(); return !s.shown ? {{ ok: true }} : s; }}", f"{what}: אף מקום לא נראה — לא מציגים")
    else:
        poll(page, f"() => {{ const w = ({WHERE_JS})(); return w === '{expected}' ? {{ ok: true }} : w; }}", f"{what}: ב-{expected}")
    return expected


@pytest.mark.parametrize("height", [800, 450])
@pytest.mark.parametrize("preview", [False, True])
def test_edit_page_the_first_place_that_is_seen_whole_and_has_room(real_pages, preview, height):
    """בגובה 800 העמוד קצר, ושורת השמירה נראית רק יחד עם אחד המקומות שמעליה; בגובה 450 (כמו טאבלט עם מקלדת פתוחה) מגיעים
    גם לשורת השמירה לבדה."""
    ctx, page, state = real_pages("edit", viewport={"width": TABLET["width"], "height": height})
    try:
        page.wait_for_selector(".cm-editor", timeout=30000)
        page.wait_for_timeout(2700)
        if preview:
            page.click('[data-action="toggle-live-preview"]')
            poll(page, "() => document.querySelector('#livePreviewRoot').classList.contains('is-active')", "התצוגה החיה דלוקה")
        state["health"] = "down"
        _type_in_editor(page, "x")
        # הלחיצה בעורך גוללת אליו, ובמסך נמוך אולי אף מקום לא נראה. גוללים אל הסרגל, המקום הראשון.
        _scroll_to(page, ".split-toolbar", "center")
        _wait_testid(page, SERVER, "ההודעה מופיעה")
        seen = [_assert_placed_where_expected(page, "בראש העמוד")]
        assert seen[0] == "live-preview", seen
        # הסרגל מעל המסך. כשהתצוגה החיה דלוקה השורה של "עורך פשוט" בחצי של העורך, והכפתורים שבה יורדים לשתי שורות על המסך.
        _scroll_past(page, ".split-toolbar")
        seen.append(_assert_placed_where_expected(page, "הסרגל מעל המסך"))
        _scroll_past(page, ".editor-switcher-row")
        seen.append(_assert_placed_where_expected(page, "גם השורה של 'עורך פשוט' מעל המסך"))
        _scroll_to(page, ".save-actions", "end")
        # שני פיקסלים מעבר: ``end`` מעגל, והשורה עלולה להיגמר שבריר מתחת למסך.
        page.evaluate("() => document.body.scrollBy({ top: 2, behavior: 'instant' })")
        page.wait_for_timeout(400)
        seen.append(_assert_placed_where_expected(page, "שורת השמירה בתחתית"))
        assert "editor-row" in seen, seen
        if height == 450:
            assert "save" in seen, seen
        s = _state(page)
        if seen[-1] == "save":
            primary = page.evaluate(RECT_JS, ".save-actions .primary-actions")
            meta = page.evaluate(RECT_JS, ".save-actions .draft-meta")
            assert meta["right"] < s["rect"]["left"] and s["rect"]["right"] < primary["left"], (meta, s["rect"], primary)
            centre = (s["rect"]["left"] + s["rect"]["right"]) / 2
            assert abs(centre - (meta["right"] + primary["left"]) / 2) < 2, "באמצע, בין 'ביטול' לפרטי הטיוטה"
    finally:
        ctx.close()


def test_edit_page_in_the_editor_row_it_sits_next_to_the_buttons_and_covers_none(real_pages):
    ctx, page, state = real_pages("edit")
    try:
        page.wait_for_selector(".cm-editor", timeout=30000)
        page.wait_for_timeout(2700)
        state["health"] = "down"
        _type_in_editor(page, "x")
        _wait_testid(page, SERVER, "ההודעה מופיעה")
        _scroll_past(page, ".split-toolbar")
        poll(page, f"() => {{ const w = ({WHERE_JS})(); return w === 'editor-row' ? {{ ok: true }} : w; }}", "בשורה של 'עורך פשוט'")
        s = _state(page)
        blocks = page.evaluate("""() => [...document.querySelectorAll('.editor-switcher-row button, .editor-switcher-row .md-toolbar-group')]
          .map(e => e.getBoundingClientRect()).filter(r => r.width > 0)
          .map(r => ({ left: r.left, top: r.top, right: r.right, bottom: r.bottom }))""")
        assert blocks and not any(_intersects(s["rect"], b) for b in blocks), "לא מכסה כפתורים"
        paste = page.evaluate(RECT_JS, ".btn-editor-paste")
        assert 0 < paste["left"] - s["rect"]["right"] < 20, f"צמודה לכפתורים, משמאל להם: {s['rect']} / {paste}"
    finally:
        ctx.close()


def test_upload_page_editor_row_next_to_the_temporary_message_and_the_file_area(real_pages):
    """במסך נמוך (כמו טאבלט עם מקלדת פתוחה): בגובה 800 השורה של "עורך פשוט" ואזור הקובץ נראים יחד, וההודעה בשורה (העדיפות)."""
    ctx, page, state = real_pages("upload", viewport={"width": TABLET["width"], "height": 450})
    try:
        page.wait_for_selector(".editor-switcher-row", timeout=30000)
        page.wait_for_timeout(2700)
        state["health"] = "down"
        _type_in_editor(page, "print(1)")
        _scroll_to(page, ".editor-switcher-row", "center")
        s = _wait_testid(page, SERVER, "בהעלאה כל תוכן הוא שינוי")
        row = page.evaluate(RECT_JS, ".editor-switcher-row")
        assert _intersects(s["rect"], row), "בלי Live Preview — בשורה של 'עורך פשוט'"
        # ההודעה הזמנית ("כל הקוד סומן") צפה באותו שטח: השתיים לא מכסות זו את זו.
        page.click(".btn-editor-select")
        status = poll(page, """() => { const e = document.querySelector('.editor-info-status');
          if (!e || !e.textContent) return 'empty'; const r = e.getBoundingClientRect();
          return { ok: true, left: r.left, top: r.top, right: r.right, bottom: r.bottom }; }""", "ההודעה הזמנית מוצגת")
        page.wait_for_timeout(200)
        s = _state(page)
        assert s["shown"] and not _intersects(s["rect"], status), (s["rect"], status)
        # למטה: הצד השמאלי של "או העלה קובץ" — וגם שם השדה נשאר לחיץ.
        # האזור כולו — התווית, השדה וההסבר שמתחתיו — צריך להיראות; גלילה אל השדה לבדו משאירה את ההסבר מתחת לקצה.
        # שני פיקסלים של מרווח: הגלילה נעצרת על פיקסל שלם והאזור בשבר, ולפי הגובה של מה שמעליו הוא יכול לצאת 0.2 פיקסל מהמסך.
        page.evaluate("""() => { const area = document.querySelector('input[name="code_file"]').parentElement;
          area.style.scrollMarginBlockEnd = '2px'; area.scrollIntoView({ block: 'end', behavior: 'instant' }); }""")
        page.wait_for_timeout(400)
        assert page.evaluate(RECT_JS, ".editor-switcher-row")["bottom"] <= 0, "הבדיקה צריכה שהשורה לא תיראה"
        s = poll(page, f"""() => {{ const s = ({STATE_JS})(); const a = document.querySelector('input[name="code_file"]').parentElement.getBoundingClientRect();
                 return s.shown && s.settled && s.rect.top >= a.top - 20 && s.rect.bottom <= a.bottom + 20 ? {{ ok: true, ...s }} : s; }}""",
                 "באזור 'או העלה קובץ'")
        area = page.evaluate("() => { const r = document.querySelector('input[name=\"code_file\"]').parentElement.getBoundingClientRect(); return { left: r.left, top: r.top, right: r.right, bottom: r.bottom }; }")
        assert _intersects(s["rect"], area) and s["rect"]["left"] - area["left"] < 30, (s["rect"], area)
        label = page.evaluate("() => { const r = document.querySelector('input[name=\"code_file\"]').parentElement.querySelector('label').getBoundingClientRect(); return { left: r.left, top: r.top, right: r.right, bottom: r.bottom }; }")
        assert not _intersects(s["rect"], label)
        cx, cy = (s["rect"]["left"] + s["rect"]["right"]) / 2, (s["rect"]["top"] + s["rect"]["bottom"]) / 2
        hit = page.evaluate("([x, y]) => { const e = document.elementFromPoint(x, y); return e && (e.name || e.tagName); }", [cx, cy])
        assert hit == "code_file", f"ההודעה חוסמת את שדה הקובץ: {hit}"
    finally:
        ctx.close()


def test_upload_page_a_chosen_file_is_a_change_and_removing_it_takes_the_notice_down(real_pages, tmp_path):
    """בהעלאה קובץ שנבחר ב"או העלה קובץ" הוא שינוי — השרת יקרא ממנו את התוכן — גם כשכל השדות ריקים. בגובה של טאבלט ובלי
    גלילה: כשנבחר קובץ, כל השדה נחשב תפוס (אורך השם אינו ידוע), ולכן ההודעה יושבת במקום אחר — ובמסך נמוך שנגלל אל השדה
    אין מקום אחר שנראה כולו, וההודעה בצדק אינה מופיעה."""
    upload = tmp_path / "snippet.py"
    upload.write_text("print(1)\n", encoding="utf-8")
    ctx, page, state = real_pages("upload")
    try:
        page.wait_for_selector(".editor-switcher-row", timeout=30000)
        page.wait_for_timeout(2700)
        state["health"] = "down"
        page.set_input_files('input[name="code_file"]', str(upload))
        s = _wait_testid(page, SERVER, "קובץ שנבחר — ההודעה מופיעה")
        assert s["row"]
        page.set_input_files('input[name="code_file"]', [])
        _wait_gone(page, "הבחירה בוטלה, והטופס ריק — אין מה לשמור")
    finally:
        ctx.close()


def test_upload_page_with_the_device_offline_says_internet(real_pages):
    ctx, page, state = real_pages("upload")
    try:
        page.wait_for_selector(".editor-switcher-row", timeout=30000)
        page.wait_for_timeout(2700)
        _type_in_editor(page, "print(1)")
        page.wait_for_timeout(600)
        # ``set_offline`` מכבה את ``navigator.onLine`` ושולח ``offline``, אבל בקשה שעוברת ב-``route`` עדיין מגיעה למטפל של
        # הבדיקה — ולכן הוא מנתק אותה בעצמו, כמו שקורה במכשיר בלי אינטרנט.
        state["health"] = "down"
        ctx.set_offline(True)
        s = _wait_testid(page, INTERNET, "אין אינטרנט במכשיר")
        assert s["title"] == "אין חיבור לאינטרנט" and s["line"] == "עוד לא ללחוץ על ״שמור״"
    finally:
        ctx.close()
