"""העורך הציבורי (``/markdown-editor``) בדפדפן אמיתי: העורך, התצוגה החיה, הטיוטה, הכפתורים וסרגל ה-MD.

**למה בדפדפן.** כמעט כל מה שהעמוד עושה קורה ב-JS: העורך עולה מ-``EditorManager``, התצוגה מתרנדרת ב-
``LivePreviewController``, והטיוטה נשמרת ב-``localStorage``. בדיקת שרת רואה רק את ה-HTML (היא ב-
``tests/test_markdown_editor_page.py``).

**איך העמוד מוגש.** מהאפליקציה האמיתית: כל בקשה של הדפדפן עוברת דרך ``route`` של Playwright ל-``test_client``
של Flask — העמוד מהראוט, הסטטיקה מ-``static``. בקשה לאתר חיצוני (CDN של גופנים ואייקונים) נחסמת, כדי שהטסט
לא ייגע ברשת; העורך והתצוגה נטענים מקבצים מקומיים (``codemirror.local.js``, ``md_preview.bundle.js``). הערכה
הציבורית מוחלפת בשתי ערכות מדומות (``tests/_editor_themes.py``), והדפדפן במצב כהה. הערכות עצמן — הבחירה, הכפתור וההחלפה —
נבדקות ב-``tests/test_markdown_editor_theme_browser.py``.

**מה הבדיקות מוכיחות שלא נראה בקוד:**

- שהעמוד לא פונה לשרת עם הטקסט: לא ל-``/api/preview/live`` (גם כשספריית ה-Markdown לא נטענה), ולא לשמירת
  העדפת העורך.
- שהטיוטה משוחזרת **לפני** הרינדור הראשון של התצוגה, ולא אחריו: הרינדור הראשון כבר מציג אותה.
- ש"התראות ▾" נסגר בלחיצה שנייה. בתפריט של עמוד העריכה תפריט המשנה נפתח בפוקוס, ובשורה הפתוחה זה היה משאיר
  אותו פתוח.

מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``).
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

import _scroll_sync_harness as sync  # noqa: E402
from _browser_harness import SHOWN_ROWS_JS, assert_the_dead_area_is_sealed, poll, shown_rtl  # noqa: E402
from _editor_themes import fake_editor_theme  # noqa: E402

HOST = "ck.test"
URL = f"http://{HOST}/markdown-editor"
DRAFT_KEY = "markdownEditorDraft.v1"

#: הבקשות שאסור לעמוד לשלוח: התצוגה החיה בשרת, ושמירת העדפת העורך (שתי הכתובות של ``savePreference``).
FORBIDDEN_PATHS = ("/api/preview/live", "/api/ui_prefs", "/api/user/preferences")

#: מתעד את התוכן של התצוגה ברגע הראשון שהיא "מעודכנת". נרשם לפני הסקריפטים של העמוד, ולכן המאזין שלו
#: ל-DOMContentLoaded רץ לפני שהבקר של התצוגה נבנה.
FIRST_RENDER_PROBE = """
document.addEventListener('DOMContentLoaded', () => {
  const status = document.querySelector('[data-preview-status]');
  const canvas = document.querySelector('[data-preview-canvas]');
  if (!status || !canvas) return;
  new MutationObserver(() => {
    if (status.dataset.state === 'ready' && window.__firstReady === undefined) {
      window.__firstReady = canvas.textContent;
    }
  }).observe(status, { attributes: true, attributeFilter: ['data-state'] });
});
"""


@pytest.fixture(scope="module")
def browser(chromium_executable):
    import webapp.app as wa

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(wa, "_get_shared_theme_cached", fake_editor_theme)
        with sync_playwright() as pw:
            try:
                b = (
                    pw.chromium.launch(executable_path=chromium_executable)
                    if chromium_executable
                    else pw.chromium.launch()
                )
            except Exception as exc:  # כשל חולף בהרמה, אחרי שהשער כבר אמר שיש דפדפן
                pytest.skip(f"Chromium לא עלה: {exc}")
            try:
                yield b, wa.app.test_client()
            finally:
                b.close()


class Session:
    """הקשר דפדפן אחד: הבקשות שנשלחו, השגיאות, והדף."""

    def __init__(self, browser, client, *, width=1280, height=900, block=(), mobile=False, color_scheme="dark",
                 reduced_motion="no-preference", rewrite=None):
        """``rewrite(path, text)`` — משנה את הטקסט של תשובה לפני שהיא מגיעה לדפדפן, לריצת בקרה על העמוד בלי חלק ממנו."""
        self.requests: list[tuple[str, str]] = []
        self.errors: list[str] = []
        self.ctx = browser.new_context(
            viewport={"width": width, "height": height},
            accept_downloads=True,
            is_mobile=mobile,
            has_touch=mobile,
            color_scheme=color_scheme,
            reduced_motion=reduced_motion,
        )
        self.ctx.add_init_script(FIRST_RENDER_PROBE)

        def handle(route):
            u = urlsplit(route.request.url)
            if u.hostname != HOST or any(u.path.endswith(name) for name in block):
                return route.abort()
            self.requests.append((route.request.method, u.path))
            r = client.open(
                u.path + (f"?{u.query}" if u.query else ""),
                method=route.request.method,
                data=route.request.post_data_buffer,
                headers={"Content-Type": route.request.headers.get("content-type", "")},
            )
            is_text = r.mimetype in ("text/html", "text/css") or "javascript" in r.mimetype
            route.fulfill(
                status=r.status_code,
                body=rewrite(u.path, r.get_data(as_text=True)) if rewrite and is_text else r.data,
                headers={k: v for k, v in r.headers.items() if k.lower() == "content-type"},
            )

        self.ctx.route("**/*", handle)
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda exc: self.errors.append(str(exc)))

    def open(self, *, wait_editor=True, wait_preview=True):
        self.page.goto(URL)
        if wait_editor:
            self.page.wait_for_selector(".cm-editor", timeout=30000)
        if wait_preview:
            self.page.wait_for_function(
                "document.querySelector('[data-preview-status]').dataset.state === 'ready'",
                timeout=30000,
            )

    def reload(self):
        self.page.reload()
        self.page.wait_for_selector(".cm-editor", timeout=30000)
        self.page.wait_for_function("window.__firstReady !== undefined", timeout=30000)

    def editor_text(self) -> str:
        return self.page.evaluate("() => window.editorManager.cmInstance.state.doc.toString()")

    def append(self, text: str):
        self.page.evaluate(
            "(t) => { const v = window.editorManager.cmInstance;"
            " v.dispatch({changes: {from: v.state.doc.length, insert: t}}); }",
            text,
        )

    def stored(self):
        return self.page.evaluate(
            f"() => JSON.parse(localStorage.getItem('{DRAFT_KEY}') || 'null')"
        )

    def wait_stored(self, predicate_js: str):
        self.page.wait_for_function(
            f"() => {{ const d = JSON.parse(localStorage.getItem('{DRAFT_KEY}') || 'null');"
            f" return ({predicate_js}); }}",
            timeout=10000,
        )

    def forbidden_requests(self):
        return [r for r in self.requests if r[1] in FORBIDDEN_PATHS]

    def close(self):
        self.ctx.close()


@pytest.fixture
def session(browser):
    b, client = browser
    s = Session(b, client)
    yield s
    s.close()


def test_the_page_runs_the_editor_and_preview_without_the_server(session):
    # מבקר שבחר בעבר בעורך הפשוט בעמוד העריכה: כאן העורך קבוע, וההעדפה שלו לא משתנה
    session.ctx.add_init_script(
        "try { localStorage.setItem('preferredEditor', 'simple'); } catch (_) {}"
    )
    session.open()

    state = session.page.evaluate(
        """() => {
      const canvas = document.querySelector('[data-preview-canvas]');
      const box = (s) => document.querySelector(s).getBoundingClientRect();
      return {
        theme: document.documentElement.getAttribute('data-theme'),
        previewOn: document.getElementById('livePreviewRoot').classList.contains('is-active'),
        canvasId: canvas.id,
        headings: canvas.querySelectorAll('h1').length,
        switchButton: !!document.querySelector('.btn-switch-editor'),
        clipboardButtons: document.querySelectorAll('.btn-editor-clip:not(.btn-editor-history)').length,
        historyButtons: document.querySelectorAll('.btn-editor-history').length,
        preference: localStorage.getItem('preferredEditor'),
        editorX: box('.split-panel--editor').x,
        previewX: box('.split-panel--preview').x,
        matchesDemo: window.editorManager.cmInstance.state.doc.toString()
          === document.getElementById('codeTextarea').defaultValue,
      };
    }"""
    )

    assert state["theme"] == "shared:everforest_dark"
    assert state["previewOn"], "התצוגה החיה לא נדלקה מעצמה"
    assert state["canvasId"] == "md-content" and state["headings"] >= 1
    assert state["matchesDemo"], "בכניסה הראשונה העורך אמור להציג את טקסט ההדגמה"
    assert not state["switchButton"], "בעורך הציבורי אין מתג עורך"
    assert state["clipboardButtons"] == 3, "בחר הכל / העתק / הדבק נשארים"
    assert state["historyButtons"] == 2, "ולפניהם בטל / בצע שוב"
    assert state["preference"] == "simple", "העמוד שינה את העדפת העורך של המבקר"
    # בעברית העורך מימין והתצוגה משמאל
    assert state["editorX"] > state["previewX"], state
    assert session.forbidden_requests() == []
    assert session.errors == []

    # הכפתור "Live Preview" נשאר, ומכבה את התצוגה שנדלקה מעצמה
    session.page.click('[data-action="toggle-live-preview"]')
    assert not session.page.evaluate(
        "() => document.getElementById('livePreviewRoot').classList.contains('is-active')"
    )


def test_without_the_markdown_library_the_page_shows_an_error_and_does_not_call_the_server(browser):
    """בעמוד העריכה, כשהרינדור בדפדפן לא זמין, הבקר פונה ל-``/api/preview/live``. כאן אין לאן לפנות — הנתיב
    דורש התחברות — ולכן העמוד מציג שגיאה ולא שולח את הטקסט."""
    b, client = browser
    s = Session(b, client, block=("md_preview.bundle.js",))
    try:
        s.open(wait_preview=False)
        s.page.wait_for_function(
            "document.querySelector('[data-preview-status]').dataset.state === 'error'",
            timeout=30000,
        )
        assert s.forbidden_requests() == []
    finally:
        s.close()


def test_a_draft_comes_back_after_reload_and_is_the_first_thing_the_preview_shows(session):
    session.open()
    session.append("\n\nטיוטה-לבדיקה-7f3a\n")
    session.wait_stored("d && d.code.includes('טיוטה-לבדיקה-7f3a') && Number.isFinite(d.savedAt)")

    session.reload()

    assert "טיוטה-לבדיקה-7f3a" in session.editor_text()
    first = session.page.evaluate("() => window.__firstReady")
    assert "טיוטה-לבדיקה-7f3a" in first, "הרינדור הראשון אחרי הטעינה הציג את ההדגמה ולא את הטיוטה"
    assert session.forbidden_requests() == []


def test_clear_leaves_the_editor_empty_also_on_the_next_visit(session):
    session.open()
    session.page.once("dialog", lambda d: d.accept())
    session.page.click('[data-md-editor-action="clear"]')

    assert session.editor_text() == ""
    session.wait_stored("d && d.code === ''")
    session.page.reload()
    session.page.wait_for_selector(".cm-editor", timeout=30000)
    assert session.editor_text() == ""


def test_load_demo_brings_back_the_demo_and_forgets_the_draft(session):
    session.open()
    session.append("\nמשהו אחר\n")
    session.wait_stored("d && d.code.includes('משהו אחר')")

    messages = []
    session.page.once("dialog", lambda d: (messages.append(d.message), d.accept()))
    session.page.click('[data-md-editor-action="load-demo"]')

    assert messages, "החלפת טקסט שנכתב בהדגמה צריכה אישור"
    demo = session.page.evaluate("() => document.getElementById('codeTextarea').defaultValue")
    assert session.editor_text() == demo
    # ההדגמה אינה טיוטה: היא נמחקת מהאחסון, כדי שהדגמה מעודכנת תגיע בביקור הבא
    session.page.wait_for_function(
        f"() => localStorage.getItem('{DRAFT_KEY}') === null", timeout=10000
    )


def test_download_saves_exactly_what_is_in_the_editor(session):
    session.open()
    session.append("\nשורה אחרונה ✓\n")
    with session.page.expect_download() as info:
        session.page.click('[data-md-editor-action="download"]')
    download = info.value

    assert download.suggested_filename == "document.md"
    with open(download.path(), encoding="utf-8") as fh:
        assert fh.read() == session.editor_text()


def test_the_inline_toolbar_and_the_alerts_menu(session):
    session.open()
    page = session.page
    toolbar = page.evaluate(
        """() => {
      const g = document.querySelector('.md-toolbar-group');
      return {display: getComputedStyle(g).display, trigger: !!document.querySelector('.md-toolbar-trigger'),
              inEditorRow: g.parentElement.classList.contains('editor-switcher-actions')};
    }"""
    )
    assert toolbar == {"display": "flex", "trigger": False, "inEditorRow": False}

    submenu = ".md-toolbar-submenu"
    visible = f"() => getComputedStyle(document.querySelector('{submenu}')).visibility"
    button = '[data-md-action="toggle-submenu"]'

    page.click(button)
    page.wait_for_function(f"({visible})() === 'visible'")
    assert page.get_attribute(button, "aria-expanded") == "true"
    # לחיצה שנייה סוגרת, גם כשהכפתור עדיין בפוקוס
    page.click(button)
    page.wait_for_function(f"({visible})() === 'hidden'")
    assert page.get_attribute(button, "aria-expanded") == "false"

    page.evaluate(
        "() => { const v = window.editorManager.cmInstance;"
        " v.dispatch({selection: {anchor: v.state.doc.length}}); v.focus(); }"
    )
    page.click(button)
    page.click('[data-md-insert="alert:tip"]')
    page.wait_for_function(f"({visible})() === 'hidden'")
    assert "::: tip" in session.editor_text()

    # Escape סוגר
    page.click(button)
    page.wait_for_function(f"({visible})() === 'visible'")
    page.keyboard.press("Escape")
    page.wait_for_function(f"({visible})() === 'hidden'")

    # וגם לחיצה מחוץ לסרגל
    page.click(button)
    page.wait_for_function(f"({visible})() === 'visible'")
    page.click("h1.md-editor-page__title")
    page.wait_for_function(f"({visible})() === 'hidden'")


def test_on_a_phone_nothing_overflows_and_the_alerts_menu_stays_on_screen(browser):
    b, client = browser
    s = Session(b, client, width=390, height=844, mobile=True)
    try:
        s.open(wait_preview=False)  # בטלפון התצוגה מוסתרת בכניסה, ומרונדרת במעבר ללשונית שלה
        s.page.tap('[data-md-action="toggle-submenu"]')
        s.page.wait_for_function(
            "getComputedStyle(document.querySelector('.md-toolbar-submenu')).visibility === 'visible'"
        )
        geo = s.page.evaluate(
            """() => {
          const r = document.querySelector('.md-toolbar-submenu').getBoundingClientRect();
          return {left: r.left, right: r.right, vw: window.innerWidth, docW: document.documentElement.scrollWidth};
        }"""
        )
        assert geo["docW"] <= geo["vw"], geo
        assert geo["left"] >= 0 and geo["right"] <= geo["vw"], geo

        # הכפתורים בגודל התוכן שלהם, באותו גובה כמו במחשב: בטלפון שורת הכפתורים היא עמודה, ו-``flex-grow`` שם
        # הוא לגובה — בגרסה מוקדמת של התיקון הוא מתח אותם ל-48px, גובה השורה (נמדד, נובמבר 2026)
        heights = (
            "() => [...new Set([...document.querySelectorAll('.btn-editor-clip')]"
            ".map((b) => Math.round(b.getBoundingClientRect().height)))]"
        )
        on_phone = s.page.evaluate(heights)
        # והקבוצה בגובה הכפתורים (שורה אחת בעורך הציבורי): בלי זה הם יושבים באמצע קבוצה גבוהה יותר
        group = s.page.evaluate(
            "() => { const g = document.querySelector('.editor-clipboard-actions').getBoundingClientRect();"
            " const b = document.querySelector('.btn-editor-select').getBoundingClientRect();"
            " return [Math.round(g.top), Math.round(b.top), Math.round(g.height), Math.round(b.height)]; }"
        )
        assert group[0] == group[1] and group[2] == group[3], group
        s.page.set_viewport_size({"width": 1280, "height": 900})
        s.page.wait_for_timeout(100)
        assert on_phone == s.page.evaluate(heights) and len(on_phone) == 1, on_phone
    finally:
        s.close()


# ---------------------------------------------------------------------------
# הפריסה, הכיוון והצ'קליסט (אוקטובר 2026 — התיקונים אחרי ההעלאה לאוויר)
# ---------------------------------------------------------------------------

DIRECTION_DOC = (
    "# כותרת\n\n- [x] התקנת ספריות Markdown\n- [Task Lists](#task-lists)\n\n"
    "| ימין | מרכז |\n|-----:|:----:|\n| טקסט | טקסט |\n\n"
    "```python\ndef f(x):\n    return x\n```\n\n    indented code\n\nשורה אחרונה\n"
)

#: הכיוון של שורה בעורך, והמרחק של התו הראשון שלה מהקצה של אזור הטקסט שבו השורה מתחילה. השורה היא הראשונה
#: שמתחילה ב-``prefix``; ``prefix`` שמסתיים ב-``$`` — השורה שזה כל הטקסט שלה.
LINE_START = """(prefix) => {
  const exact = prefix.endsWith('$') ? prefix.slice(0, -1) : null;
  const line = Array.from(document.querySelectorAll('.cm-line'))
    .find((l) => (exact !== null ? l.textContent === exact : l.textContent.startsWith(prefix)));
  if (!line) return null;
  const node = document.createTreeWalker(line, NodeFilter.SHOW_TEXT).nextNode();
  const range = document.createRange();
  range.setStart(node, 0);
  range.setEnd(node, 1);
  const ch = range.getBoundingClientRect();
  const content = document.querySelector('.cm-content').getBoundingClientRect();
  const direction = getComputedStyle(line).direction;
  return {direction, gap: direction === 'rtl' ? content.right - ch.right : ch.left - content.left};
}"""


def _set_editor(page, text):
    page.evaluate(
        "(t) => { const v = window.editorManager.cmInstance;"
        " v.dispatch({changes: {from: 0, to: v.state.doc.length, insert: t}}); }",
        text,
    )


def test_the_editor_is_right_to_left_except_code_blocks(session):
    """כל העורך מימין לשמאל, ורק קוד — בלוק עם הגדרות שלו, או מוזח — משמאל לימין. עד התיקון כל שורה קיבלה את
    הכיוון של האות החזקה הראשונה בה, ולכן ``- [x] משימה`` (x היא אות לטינית), שורת היישור של טבלה (בלי אותיות
    בכלל) וקישור באנגלית בתוכן העניינים יצאו משמאל לימין בתוך מסמך עברי."""
    session.open()
    page = session.page
    _set_editor(page, DIRECTION_DOC)
    page.wait_for_timeout(300)

    for prefix in ("- [x] התקנת", "|-----:|", "- [Task Lists]", "| ימין", "שורה אחרונה"):
        line = page.evaluate(LINE_START, prefix)
        assert line and line["direction"] == "rtl", (prefix, line)
    for prefix in ("```python", "def f(x):", "    return x", "```$", "    indented code"):
        line = page.evaluate(LINE_START, prefix)
        assert line and line["direction"] == "ltr", (prefix, line)


#: האם התווים של שורה בעורך מצוירים לפי הסדר משמאל לימין, מהתו שבמיקום ``from`` ועד הסוף.
DRAWN_IN_ORDER = """([text, from]) => {
  const line = [...document.querySelectorAll('.cm-line')].find((l) => l.textContent === text);
  const walk = document.createTreeWalker(line, NodeFilter.SHOW_TEXT);
  const lefts = [];
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    for (let i = 0; i < n.data.length; i += 1) {
      const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 1);
      lefts.push(r.getBoundingClientRect().left);
    }
  }
  return lefts.slice(from).every((x, i, all) => !i || x >= all[i - 1]);
}"""


def test_an_english_line_in_the_editor_keeps_its_period_at_the_end(session):
    """התוסף משותף עם עמודי העריכה וההעלאה, ושם נבדקים גם הסמן, הלחיצה וההקלדה (``tests/test_edit_page_frame_browser.py``).
    כאן — שהכלל מגיע גם לעורך הציבורי, ושסימני ה-Markdown שבתחילת השורה נשארים מחוץ לבידוד."""
    session.open()
    page = session.page
    lines = {
        "It is short.": 0, "## What is it?": 3, "1. Step one.": 3, "> - Quote me!": 4,
        "::: note Read this!": 4, "!!! tip Try it!": 4,
    }
    _set_editor(page, "\n\n".join([*lines, "CodeKeeper הוא כלי.", "مرحبا Hello كيف."]) + "\n")
    page.wait_for_timeout(300)
    for text, markers in lines.items():
        assert page.evaluate(DRAWN_IN_ORDER, [text, markers]), text
        # הסימנים שבתחילת השורה בקצה הימני, ולכן השורה כולה אינה משמאל לימין
        assert page.evaluate(DRAWN_IN_ORDER, [text, 0]) == (markers == 0), text
    assert not page.evaluate(DRAWN_IN_ORDER, ["مرحبا Hello كيف.", 0]), "ערבית נקראת מימין לשמאל, כמו עברית"
    assert not page.evaluate(DRAWN_IN_ORDER, ["CodeKeeper הוא כלי.", 0]), "בקרה: שורה עם עברית לא מסודרת משמאל לימין"


def test_an_address_in_the_editor_looks_like_in_the_preview_beside_it(session):
    """אותה שורה בעורך ובתצוגה החיה שלידו: אותו סדר על המסך. הסמן, הלחיצה וההקלדה נבדקים בעמוד העריכה
    (``tests/test_edit_page_frame_browser.py``) — התוסף משותף, וכאן שהכלל מגיע גם לעורך הציבורי."""
    session.open()
    page = session.page
    lines = ["ראו https://example.com/תחקור-איך-נבנה/אוטומציה-בקלות כאן", "ראו https://example.com/docs/ כאן."]
    _set_editor(page, "\n\n".join(lines) + "\n")
    shown = poll(page, "(texts) => { const rowsOf = " + SHOWN_ROWS_JS + ";"
                 " const find = (sel, t) => [...document.querySelectorAll(sel)].find((e) => e.textContent.trim() === t);"
                 " const pairs = texts.map((t) => [find('.cm-line', t), find('[data-preview-canvas] p', t)]);"
                 " if (pairs.some((p) => p.some((e) => !e))) return 'not rendered yet';"
                 " return {ok: true, pairs: pairs.map((p) => p.map((e) => rowsOf(e).map((r) => r.text)))}; }",
                 "השורות בעורך ובתצוגה", lines)["pairs"]
    expected = [
        f"{shown_rtl('כאן')} https://example.com/{shown_rtl('תחקור-איך-נבנה')}/{shown_rtl('אוטומציה-בקלות')} {shown_rtl('ראו')}",
        f".{shown_rtl('כאן')} https://example.com/docs/ {shown_rtl('ראו')}",
    ]
    assert shown == [[[line], [line]] for line in expected], shown


def test_an_address_that_wraps_starts_on_the_left_in_the_editor_and_in_the_preview(session):
    """כתובת לבדה בשורה, שנשברת: בעורך ובתצוגה שלידו כל שורה מתחילה מהקצה השמאלי, וכתובת קצרה נשארת בשניהם בימין. בלי
    עברית בכתובת, כי עברית מקודדת מוצגת בתצוגה מפוענחת, וזה כבר לא אותו טקסט."""
    session.open()
    page = session.page
    long, short = f"https://example.com/{'docs-and-more/' * 16}", "https://example.com/a/"
    _set_editor(page, f"{long}\n\n{short}\n")
    gaps = poll(page, "(texts) => { const rowsOf = " + SHOWN_ROWS_JS + ";"
                " const find = (sel, t) => [...document.querySelectorAll(sel)].find((e) => e.textContent.trim() === t);"
                " const pairs = texts.map((t) => [find('.cm-line', t), find('[data-preview-canvas] p', t)]);"
                " if (pairs.some((p) => p.some((e) => !e))) return 'not rendered yet';"
                " const gap = (e) => { const area = e.matches('.cm-line') ? e.closest('.cm-content') : e, box = area.getBoundingClientRect();"
                "   return rowsOf(e).map((r) => [Math.round(r.left - box.left), Math.round(box.right - r.right)]); };"
                " return {ok: true, pairs: pairs.map((p) => p.map(gap))}; }",
                "השורות בעורך ובתצוגה", [long, short])["pairs"]
    for name, rows in zip(("עורך", "תצוגה"), gaps[0]):
        assert len(rows) > 1 and all(left <= 6 for left, _ in rows), (name, rows)
    for name, rows in zip(("עורך", "תצוגה"), gaps[1]):
        assert len(rows) == 1 and rows[0][1] <= 6 < rows[0][0], (name, rows)


#: כל סוג של בלוק, כל אחד אחרי פסקה משלו. הבלוק בלי אותיות לא כאן: בו העורך והתצוגה שונים בכוונה.
BLOCKS_DOC = """בלוק מספר 1:

```
זה הקישור לעורך שלנו:
https://codekeeper.dev/markdown-editor
יש לו גם class חדש, תגידו לי מה דעתכם
```

בלוק מספר 2:

```python
# הערה ארוכה בעברית על מה שקורה כאן
```

בלוק מספר 3:

```
npm install
```

בלוק מספר 4:

````
כך מריצים את הסקריפט הזה, צעד אחר צעד:
```python
print("hi")
```
וזה הכול, בהצלחה לכולם
````

בלוק מספר 5:

```text
הסבר עם תג שאינו קוד
```

בלוק מספר 6:

    הסבר מוזח בעברית

בלוק מספר 7:

    npm run build
"""

#: הכיוון של כל שורת קוד בעורך, לפי הטקסט שלה. ``.cm-line`` מכיל את השורה כמו שהיא במקור.
EDITOR_SIDES = """() => Object.fromEntries(Array.from(document.querySelectorAll('.cm-line'))
  .filter((l) => l.textContent.trim()).map((l) => [l.textContent.trim(), getComputedStyle(l).direction]))"""

#: אותו דבר בתצוגה החיה: הכיוון של המקום שבו השורה מתחילה — דוגמה פנימית יורשת את זה של העטיפה שלה, וכל השאר את של ה-``pre``.
#: לפי המיקום בטקסט, כי ההדגשה מפצלת שורה לכמה צמתים.
PREVIEW_SIDES = """() => {
  const sides = {};
  document.querySelectorAll('[data-preview-canvas] pre code').forEach((code) => {
    const inner = Array.from(code.querySelectorAll('.rtl-code-ltr')).map((span) => {
      const before = document.createRange();
      before.setStart(code, 0);
      before.setEndBefore(span);
      const from = before.toString().length;
      return {from, to: from + span.textContent.length, side: getComputedStyle(span).direction};
    });
    let at = 0;
    code.textContent.split('\\n').forEach((line) => {
      const wrapper = inner.find((r) => r.from <= at && at < r.to);
      if (line.trim()) sides[line.trim()] = wrapper ? wrapper.side : getComputedStyle(code.closest('pre')).direction;
      at += line.length + 1;
    });
  });
  return sides;
}"""


def test_every_code_block_stands_on_the_same_side_in_the_editor_and_in_the_preview(session):
    session.open()
    page = session.page
    _set_editor(page, BLOCKS_DOC)
    _wait_preview_text(page, "npm run build")
    editor, preview = page.evaluate(EDITOR_SIDES), page.evaluate(PREVIEW_SIDES)

    # שורה אחת לפחות מכל בלוק
    lines = {
        "זה הקישור לעורך שלנו:": "rtl", "https://codekeeper.dev/markdown-editor": "rtl",
        "# הערה ארוכה בעברית על מה שקורה כאן": "ltr", "npm install": "ltr",
        "כך מריצים את הסקריפט הזה, צעד אחר צעד:": "rtl", 'print("hi")': "ltr", "וזה הכול, בהצלחה לכולם": "rtl",
        "הסבר עם תג שאינו קוד": "rtl", "הסבר מוזח בעברית": "rtl", "npm run build": "ltr",
    }
    assert {line: editor.get(line) for line in lines} == lines
    assert {line: preview.get(line) for line in lines} == lines
    # ושורות הגדר עם הבלוק שלהן; הגדר של הדוגמה הפנימית עם הדוגמה
    assert editor["````"] == "rtl" and editor["```text"] == "rtl", editor
    # והשורה מצוירת מהקצה שלה
    for prefix, side in (("זה הקישור", "rtl"), ("הסבר עם תג", "rtl"), ('print("hi")', "ltr"), ("npm install", "ltr")):
        line = page.evaluate(LINE_START, prefix)
        assert line["direction"] == side and 5 <= line["gap"] <= 8, (prefix, line)


def test_a_block_that_was_just_opened_stays_on_the_right_until_it_has_letters(session):
    """בלוק בלי תג ובלי אף אות נשאר מימין, ולא קופץ שמאלה וחוזר באות העברית הראשונה. והטקסט העברי שאחרי גדר שעוד לא נסגרה
    לא זז."""
    session.open()
    page = session.page
    _set_editor(page, "פסקה קיימת\n")
    page.evaluate("() => { const v = window.editorManager.cmInstance; v.focus(); v.dispatch({selection: {anchor: 0}}); }")

    def sides():
        return page.evaluate("() => Array.from(document.querySelectorAll('.cm-line')).map((l) => getComputedStyle(l).direction)")

    page.keyboard.type("```")
    page.keyboard.press("Enter")
    assert set(sides()) == {"rtl"}, "רק נפתח, והפסקה שאחריו בתוכו"
    page.keyboard.type("123 ")
    assert set(sides()) == {"rtl"}, "עדיין בלי אותיות"
    page.keyboard.type("של")
    assert set(sides()) == {"rtl"}
    _set_editor(page, "```\n1\n```\nפסקה")
    assert sides() == ["rtl"] * 4
    _set_editor(page, "```\nnpm\n```\nפסקה")
    assert sides() == ["ltr", "ltr", "ltr", "rtl"]


def test_a_long_block_keeps_its_side_while_scrolling(session):
    """ההכרעה על הבלוק כולו: בחלק שגלוי אחרי הגלילה אין אף אות עברית, והוא עדיין של בלוק עברי."""
    session.open()
    page = session.page
    # אותיות עבריות רק בהתחלה, והן יותר מ-30% מכל הבלוק
    block = ["הסבר ארוך בעברית על כל מה שמופיע ברשימה הזאת"] * 150 + [f"item {n}" for n in range(400)]
    _set_editor(page, "```\n" + "\n".join(block) + "\n```\n")
    page.evaluate("() => { const s = window.editorManager.cmInstance.scrollDOM; s.scrollTop = s.scrollHeight; }")
    page.wait_for_function(
        "() => Array.from(document.querySelectorAll('.cm-line')).some((l) => l.textContent === 'item 399')", timeout=10000)
    shown = page.evaluate(
        "() => Array.from(document.querySelectorAll('.cm-line')).filter((l) => l.textContent.startsWith('item'))"
        ".map((l) => getComputedStyle(l).direction)")
    assert len(shown) > 5 and set(shown) == {"rtl"}, shown
    assert page.evaluate("() => !Array.from(document.querySelectorAll('.cm-line')).some((l) => /[א-ת]/.test(l.textContent))")


def test_the_editor_does_not_wait_for_the_big_bundle_and_is_right_from_the_first_paint(browser):
    """הבאנדל של התצוגה (7MB) מגיע אחרי העורך ברשת איטית. העורך עולה בלעדיו, והבלוק העברי כבר מימין."""
    b, client = browser
    s = Session(b, client)
    held = []
    try:
        s.ctx.route("**/md_preview.bundle.js*", lambda route: held.append(route))
        s.ctx.add_init_script(
            f"localStorage.setItem('{DRAFT_KEY}', JSON.stringify({{code: {json.dumps(BLOCKS_DOC)}, savedAt: Date.now()}}));")
        s.page.goto(URL, wait_until="commit")
        s.page.wait_for_selector(".cm-editor", timeout=30000)
        assert held and s.page.evaluate("() => typeof window.markdownit") == "undefined", "הבאנדל עוד לא רץ"
        sides = s.page.evaluate(EDITOR_SIDES)
        assert sides["זה הקישור לעורך שלנו:"] == "rtl" and sides["npm install"] == "ltr", sides
    finally:
        for route in held:
            route.abort()
        s.close()


def test_without_the_direction_rule_code_blocks_stay_on_the_left_with_a_warning(browser):
    b, client = browser
    s = Session(b, client, block=("rtl-code.js",))
    warnings = []
    s.page.on("console", lambda message: warnings.append(message.text) if message.type == "warning" else None)
    try:
        s.open(wait_preview=False)
        _set_editor(s.page, BLOCKS_DOC)
        s.page.wait_for_timeout(200)
        sides = s.page.evaluate(EDITOR_SIDES)
        assert sides["זה הקישור לעורך שלנו:"] == "ltr" and sides["npm install"] == "ltr" and sides["בלוק מספר 1:"] == "rtl", sides
        assert any("codeBlockLtrLines" in text for text in warnings), warnings
    finally:
        s.close()


def test_a_block_without_a_language_is_plain_text(session):
    """בלי תג, ועם תג שהספרייה לא מכירה: בלי צבעים, עם התווית של מה שכתוב, ובאותו ריפוד כמו בלוק צבוע. קודם הטקסט העברי
    סומן כ-``Cpp``, והקישור נצבע מה-``//`` ועד סופו כהערה."""
    session.open()
    page = session.page
    link = "זה הקישור לעורך שלנו:\nhttps://codekeeper.dev/markdown-editor\nיש לו גם class חדש, תגידו לי מה דעתכם"
    _set_editor(page, f"```\n{link}\n```\n\n```env\nAPI_URL=https://a.example\n```\n\n```.env\nA=1\n```\n\n"
                      "```diff\n- old\n+ new\n```\n\n```python\ndef last(): pass\n```\n")
    _wait_preview_text(page, "def last")
    blocks = page.evaluate("""() => Array.from(document.querySelectorAll('[data-preview-canvas] pre')).map((pre) => {
      const code = pre.querySelector('code');
      return {label: pre.parentElement.querySelector('.md-code-lang').textContent.trim(), text: code.textContent.trim(),
              tokens: code.querySelectorAll('[class^=hljs-]').length, padding: getComputedStyle(code).padding,
              overflow: getComputedStyle(code).overflowX, classes: code.className};
    })""")
    assert [b["label"] for b in blocks] == ["טקסט", "Env", ".Env", "Diff", "Python"], blocks
    assert [b["tokens"] > 0 for b in blocks] == [False, False, False, True, True], blocks
    assert blocks[0]["text"] == link and "language-" not in blocks[0]["classes"], blocks[0]
    assert len({(b["padding"], b["overflow"]) for b in blocks}) == 1, blocks


def test_the_editor_has_no_gutter_and_the_text_keeps_off_the_edge(session):
    """בלי מספרי שורות ובלי חיצי קיפול. והטקסט מתחיל 6px מהקצה, בשני הכיוונים: הריווח של CodeMirror לשורה הוא
    ``0 2px 0 6px`` — 6px משמאל — ובעורך מימין לשמאל ההתחלה היא דווקא הצד עם 2px, והטקסט נצמד לגבול.
    """
    session.open()
    page = session.page
    _set_editor(page, DIRECTION_DOC)
    page.wait_for_timeout(300)

    assert page.evaluate("() => document.querySelectorAll('.cm-gutters').length") == 0
    for prefix in ("- [x] התקנת", "def f(x):"):
        line = page.evaluate(LINE_START, prefix)
        assert line and 5 <= line["gap"] <= 8, (prefix, line)


def test_the_editor_and_preview_have_no_dead_rows(session):
    session.open()
    state = session.page.evaluate(
        """() => {
      const box = (s) => { const e = document.querySelector(s); return e ? e.getBoundingClientRect() : null; };
      const toggle = box('.split-toggle'), tools = box('.md-toolbar-group');
      const canvas = box('.split-preview-canvas'), panel = box('.split-panel--preview');
      const first = box('[data-preview-canvas] > :first-child');
      const canvasEl = document.querySelector('.split-preview-canvas');
      return {
        toggleInToolbar: !!document.querySelector('.split-toolbar .split-toggle'),
        toolsInToolbar: !!document.querySelector('.split-toolbar .md-toolbar-group'),
        sameRow: Math.abs((toggle.top + toggle.height / 2) - (tools.top + tools.height / 2)) < 10,
        toggleLeftOfTools: toggle.right <= tools.left,
        labelWidth: box('#editorContainer > label').width,
        separateStatusRow: !!document.querySelector('.editor-info'),
        metaDisplay: getComputedStyle(document.querySelector('[data-preview-meta]')).display,
        statusDisplay: getComputedStyle(document.querySelector('[data-preview-status]')).display,
        // הפאנל נושא גבול של פיקסל אחד בצד שלו (border-inline-start), ולכן ההשוואה היא לרוחב שבתוך הגבול
        canvasFillsPanel: Math.abs(canvas.left - panel.left) < 1
          && Math.abs(canvas.width - document.querySelector('.split-panel--preview').clientWidth) < 1,
        firstGap: first.top - canvas.top,
        canvasPadTop: parseFloat(getComputedStyle(canvasEl).paddingTop),
        card: !!document.querySelector('.md-editor-page__card'),
      };
    }"""
    )

    assert state["toggleInToolbar"] and state["toolsInToolbar"]
    assert state["sameRow"], "Live Preview אמור לשבת בשורה של כלי ה-MD"
    assert state["toggleLeftOfTools"], "Live Preview בקצה השמאלי של השורה"
    assert state["labelWidth"] <= 1, "התווית של העורך מוסתרת ויזואלית"
    assert not state["separateStatusRow"], "אין שורה נפרדת להודעה הזמנית"
    assert state["metaDisplay"] == "none" and state["statusDisplay"] == "none"
    # פס הגלילה של התצוגה על קצה הפאנל: מי שגולל הוא ה-canvas, והוא ממלא את הפאנל
    assert state["canvasFillsPanel"], state
    # בלי margin מעל האלמנט הראשון: הרווח הוא רק הריפוד של ה-canvas
    assert abs(state["firstGap"] - state["canvasPadTop"]) < 1, state
    assert not state["card"]


#: גובה שורת הכפתורים ומיקום העורך — מה שהודעה זמנית אסור לה להזיז.
ROW_AND_EDITOR = (
    "() => ({row: document.querySelector('.editor-switcher-row').getBoundingClientRect().height,"
    " cm: document.querySelector('.codemirror-container').getBoundingClientRect().top})"
)

#: ההודעה הארוכה ביותר של סרגל ה-MD — הארוכה מבין אלה ששורת העורך מציגה.
LONG_NOTICE = "הוזרק: התראה - הערה"


def test_a_notice_in_the_editor_row_does_not_move_the_editor(browser):
    """ההודעה הזמנית ("כל הקוד סומן") צפה בקצה שורת הכפתורים, ואינה תופסת בה מקום. ברוחב 1024 בדיוק זה מה שנבדק:
    עד נובמבר 2026 היא ישבה במקום התווית "קיצורי מקלדת זמינים", שהחזיקה לה את המקום. התווית הוסרה מכל עמודי
    העורך, ובלי ההודעה הצפה — נמדד — הודעה ארוכה הורידה את העורך 17px ברוחב הזה."""
    b, client = browser
    s = Session(b, client, width=1024, height=900)
    try:
        s.open()
        page = s.page
        assert page.evaluate(
            "() => !document.querySelector('.editor-switcher').textContent.includes('קיצורי מקלדת')"
        ), 'התווית "קיצורי מקלדת זמינים" הוסרה'
        before = page.evaluate(ROW_AND_EDITOR)
        page.click(".btn-editor-select")
        page.wait_for_function(
            "document.querySelector('.editor-info-status').textContent.trim() !== ''"
        )
        assert page.evaluate(ROW_AND_EDITOR) == before
        page.evaluate(
            "(m) => { document.querySelector('.editor-info-status').textContent = m; }", LONG_NOTICE
        )
        after = page.evaluate(
            """() => {
          const status = document.querySelector('.editor-info-status').getBoundingClientRect();
          const row = document.querySelector('.editor-switcher-row').getBoundingClientRect();
          return {
            row: row.height,
            cm: document.querySelector('.codemirror-container').getBoundingClientRect().top,
            insideRow: status.top >= row.top && status.bottom <= row.bottom && status.left >= row.left - 1,
          };
        }"""
        )
        assert after["insideRow"], after
        assert {"row": after["row"], "cm": after["cm"]} == before, (before, after)
    finally:
        s.close()


TASK_DOC = '# משימות\n\n<a id="top"></a>\n\n- [ ] ראשונה\n- [x] שנייה\n\n> - [ ] בציטוט\n\n1. [ ] ממוספרת\n'


def test_clicking_a_task_in_the_preview_changes_its_line_in_the_editor(session):
    """הטקסט הוא מקור האמת: לחיצה בתצוגה משנה את ``[ ]`` / ``[x]`` בשורה הנכונה בעורך. שורת העוגן שמעל
    המשימות מוסרת לפני הפענוח, ולכן מספרי השורות של markdown-it זזים — והטסט מוודא שהשורה בעורך נכונה בכל זאת.
    והפוקוס לא עובר לעורך (בנייד, הוא היה פותח מקלדת)."""
    session.open()
    page = session.page
    page.evaluate("(t) => window.editorManager.setEditorContent(t)", TASK_DOC)
    boxes = "#md-content input.task-list-item-checkbox"
    page.wait_for_function(f"document.querySelectorAll('{boxes}').length === 4")
    assert page.evaluate(
        f"() => Array.from(document.querySelectorAll('{boxes}')).every((b) => !b.disabled)"
    )

    def lines():
        return session.editor_text().split("\n")

    page.locator(boxes).nth(0).click()
    page.wait_for_function("() => window.editorManager.getEditorContent().includes('- [x] ראשונה')")
    assert not page.evaluate("() => document.activeElement.isContentEditable")
    # מחוץ לתצוגה החיה — דפדפן הריפו וכרטיסי החיפוש, שאין להם טקסט לשנות — הצ'קבוקס נשאר לקריאה בלבד
    readonly = page.evaluate(
        """async () => {
      const div = document.createElement('div');
      const rendered = await window.MarkdownLiveRenderer.renderWithAnchors('- [ ] a');
      div.innerHTML = rendered.html;
      await window.MarkdownLiveRenderer.enhance(div, rendered.anchors, {});
      return div.querySelector('input').disabled;
    }"""
    )
    assert readonly
    page.locator(boxes).nth(1).click()
    page.locator(boxes).nth(2).click()
    page.locator(boxes).nth(3).click()
    page.wait_for_function(
        "() => window.editorManager.getEditorContent().includes('1. [x] ממוספרת')"
    )
    assert lines()[4:10] == [
        "- [x] ראשונה",
        "- [ ] שנייה",
        "",
        "> - [x] בציטוט",
        "",
        "1. [x] ממוספרת",
    ]


def test_a_task_click_on_a_stale_preview_does_not_write(session):
    """המיפוי לשורות נכון רק לטקסט שממנו התצוגה רונדרה. כשהטקסט השתנה ועוד לא רונדר מחדש — כאן נוספה משימה
    בראש המסמך — השורה שהצ'קבוקס של "ב" ממופה אליה היא עכשיו "א", ולחיצה הייתה מסמנת את "א". במקום זה היא לא
    כותבת, והצ'קבוקס חוזר למצבו. ואחרי שהתצוגה מתרנדרת מהטקסט החדש, הלחיצה עובדת על השורה הנכונה."""
    session.open()
    page = session.page
    page.evaluate("(t) => window.editorManager.setEditorContent(t)", "- [ ] א\n- [ ] ב\n")
    boxes = "#md-content input.task-list-item-checkbox"
    page.wait_for_function(f"document.querySelectorAll('{boxes}').length === 2")
    page.wait_for_timeout(700)

    page.evaluate(
        "() => { const v = window.editorManager.cmInstance;"
        " v.dispatch({changes: {from: 0, insert: '- [ ] חדש\\n'}});"
        f" document.querySelectorAll('{boxes}')[1].click(); }}"
    )
    assert page.evaluate(f"() => document.querySelectorAll('{boxes}')[1].checked") is False
    assert session.editor_text() == "- [ ] חדש\n- [ ] א\n- [ ] ב\n"

    page.wait_for_function(f"document.querySelectorAll('{boxes}').length === 3")
    page.locator(boxes).nth(2).click()
    page.wait_for_function(
        "() => window.editorManager.getEditorContent() === '- [ ] חדש\\n- [ ] א\\n- [x] ב\\n'"
    )


def test_the_alerts_menu_is_not_clipped_by_the_split_view(browser):
    """שורת הכלים יושבת בראש ה-Split View, וה-Split View חותך את מה שיוצא ממנו (overflow: hidden). במסך נמוך
    תפריט ההתראות ארוך מה-Split View כולו, ובלי ``md-toolbar-open`` החלק התחתון שלו היה נחתך."""
    b, client = browser
    s = Session(b, client, width=1100, height=460)
    try:
        s.open()
        page = s.page
        page.evaluate(
            "() => document.getElementById('livePreviewRoot').scrollIntoView({block: 'start'})"
        )
        page.click('[data-md-action="toggle-submenu"]')
        page.wait_for_function(
            "getComputedStyle(document.querySelector('.md-toolbar-submenu')).visibility === 'visible'"
        )
        geo = page.evaluate(
            """() => {
          const menu = document.querySelector('.md-toolbar-submenu').getBoundingClientRect();
          const root = document.getElementById('livePreviewRoot').getBoundingClientRect();
          window.scrollBy(0, menu.bottom - window.innerHeight + 20);
          const m = document.querySelector('.md-toolbar-submenu').getBoundingClientRect();
          const hit = document.elementFromPoint(m.left + m.width / 2, m.bottom - 12);
          const visible = !!(hit && hit.closest('.md-toolbar-submenu'));
          return {menuBottom: menu.bottom, rootBottom: root.bottom, visible};
        }"""
        )
        # התנאי של הבדיקה: התפריט באמת יוצא מה-Split View
        assert geo["menuBottom"] > geo["rootBottom"], geo
        assert geo["visible"], "החלק התחתון של תפריט ההתראות נחתך"
    finally:
        s.close()


# ---------------------------------------------------------------------------
# סבב שלישי (אוקטובר 2026): התצוגה, הכפתור, הגובה, ההדבקה והקו בין הפאנלים
# ---------------------------------------------------------------------------

HEADINGS_DOC = "# ראשית\n\n## משנה\n\n#### רביעית\n\n##### חמישית\n\n###### שישית\n\nסוף\n"


def _wait_preview_text(page, text):
    page.wait_for_function(
        "(t) => document.querySelector('[data-preview-canvas]').textContent.includes(t)",
        arg=text,
        timeout=10000,
    )


def test_the_preview_has_no_pilcrows_and_shows_h5_h6_as_written(session):
    """בתצוגה החיה אין ``¶`` ליד כותרת, ו-H5 ו-H6 אינן כותרות: הן נשארות כמו שנכתבו, ``##### טקסט``, כפסקה —
    הגופן שלהן היה קטן מטקסט רגיל. H1 עד H4 נשארות כותרות, עם מזהה שקישור בתוכן עניינים קופץ אליו.
    """
    session.open()
    page = session.page
    _set_editor(page, HEADINGS_DOC)
    _wait_preview_text(page, "שישית")
    state = page.evaluate(
        """() => {
      const c = document.querySelector('[data-preview-canvas]');
      return {
        pilcrows: c.querySelectorAll('.header-anchor').length,
        h4: !!c.querySelector('h4'),
        h5h6: c.querySelectorAll('h5, h6').length,
        paragraphs: Array.from(c.querySelectorAll('p')).map((p) => p.textContent.trim()),
        h1Id: c.querySelector('h1').id,
      };
    }"""
    )
    assert state["pilcrows"] == 0, state
    assert state["h4"] and state["h5h6"] == 0, state
    assert "##### חמישית" in state["paragraphs"] and "###### שישית" in state["paragraphs"], state
    assert state["h1Id"], state


def test_the_repo_browser_renderer_keeps_its_pilcrows_and_h5_h6(session):
    """הבחירה של התצוגה החיה היא וריאנט משלה (``livePreview`` ב-``RENDERER_VARIANTS``): הרינדור שדפדפן הריפו
    וכרטיסי החיפוש בתיעוד משתמשים בו — בלי ``variant`` — לא השתנה."""
    session.open()
    html = session.page.evaluate(
        "async () => (await window.MarkdownLiveRenderer.renderWithAnchors('# א\\n\\n##### ה')).html"
    )
    assert "header-anchor" in html and "<h5" in html, html


def _rgb(colour: str) -> list[float]:
    """הערוצים של צבע מחושב — ``rgb(...)`` / ``rgba(...)``, או ``color(srgb r g b / a)`` (מה ש-color-mix מחזיר)."""
    import re

    numbers = [float(n) for n in re.findall(r"[\d.]+", colour)]
    if colour.startswith("color(srgb"):
        return [round(n * 255, 1) for n in numbers[:3]] + numbers[3:4]
    return numbers


def test_a_separator_is_a_thin_line_in_the_paper_ink_and_headings_have_no_underline(session):
    """``---`` הוא קו של פיקסל אחד, בצבע הדיו של הנייר בשקיפות, עם מרווח. עד התיקון לא היה לו כלל, והדפדפן צייר
    קו "בולט" אפור. ול-H1 ול-H2 אין קו תחתון — הוא היה בצבע אפור-בהיר קבוע, שלא עקב אחרי הערכה."""
    session.open()
    page = session.page
    _set_editor(page, "# ראשית\n\n## משנה\n\nלפני\n\n---\n\nאחרי\n")
    _wait_preview_text(page, "אחרי")
    state = page.evaluate(
        """() => {
      const c = document.querySelector('[data-preview-canvas]');
      const hr = getComputedStyle(c.querySelector('hr'));
      return {
        height: hr.height, borderTop: hr.borderTopWidth, borderBottom: hr.borderBottomWidth,
        background: hr.backgroundColor, marginTop: parseFloat(hr.marginTop),
        ink: getComputedStyle(c).color,
        h1: getComputedStyle(c.querySelector('h1')).borderBottomWidth,
        h2: getComputedStyle(c.querySelector('h2')).borderBottomWidth,
      };
    }"""
    )
    assert (
        state["height"] == "1px" and state["borderTop"] == "0px" and state["borderBottom"] == "0px"
    ), state
    background, ink = _rgb(state["background"]), _rgb(state["ink"])
    assert all(abs(a - b) <= 1 for a, b in zip(background[:3], ink[:3])), state
    assert len(background) == 4 and 0.1 < background[3] < 0.4, state
    assert state["marginTop"] > 8, state
    assert state["h1"] == "0px" and state["h2"] == "0px", state


def test_the_toggle_says_what_it_does(session):
    """כשהתצוגה פתוחה הכפתור אומר "הסתר תצוגה", עם עין חצויה; כשהיא סגורה — "Live Preview". בלי ``aria-pressed``:
    הכיתוב כבר אומר מה הלחיצה תעשה."""
    session.open()
    page = session.page
    read = """() => { const b = document.querySelector('.split-toggle'); return {
      text: b.querySelector('.split-toggle__text').textContent.trim(), icon: b.querySelector('i').className,
      pressed: b.getAttribute('aria-pressed'),
      active: document.getElementById('livePreviewRoot').classList.contains('is-active')}; }"""
    on = page.evaluate(read)
    assert on["active"] and on["text"] == "הסתר תצוגה" and "fa-eye-slash" in on["icon"], on
    assert on["pressed"] is None, on
    page.click('[data-action="toggle-live-preview"]')
    off = page.evaluate(read)
    assert not off["active"] and off["text"] == "Live Preview" and "fa-columns" in off["icon"], off
    assert off["pressed"] is None, off


def test_the_text_below_the_editor_is_open_and_scrolling_past_the_end_moves_the_page(session, monkeypatch):
    """מה שמתחת לעורך גלוי, חוץ מהפרטים של ה-RTL, שבבלוק מתקפל סגור (עד 25.12.2026 כולו היה מקופל). וגלילה בעורך או בתצוגה, כשהם כבר בסוף, ממשיכה לגלול את
    העמוד — כמו בעמודי העריכה וההעלאה. מאוקטובר 2026 עד נובמבר 2026 היה כאן ``overscroll-behavior: contain``, שעצר
    את הגלילה בסוף, ובקשת המשתמש הייתה לבטל אותו. הבדיקה גוללת בגלגלת אמיתית, ולא בודקת את ה-CSS: מי שנגלל באתר
    הוא ה-``body`` (``overflow-y: auto`` שם), ולא החלון."""
    # עם הכלי, כמו באתר: בלעדיו אין בעמוד את החלק על ה-AI (``tests/test_editor_tidy_route.py``)
    monkeypatch.setenv("EDITOR_TIDY_MODEL", "m")
    session.open()
    page = session.page
    state = page.evaluate(
        """() => {
      const about = document.querySelector('.md-editor-page__about');
      const folded = [...about.querySelectorAll('details')];
      const shown = (el) => el.getClientRects().length > 0;
      return {headings: [...about.querySelectorAll('h2')].map((h) => [h.textContent, shown(h) && !h.closest('details')]),
              folded: folded.map((d) => [d.querySelector('summary').textContent, d.open])};
    }"""
    )
    assert state["headings"] == [[title, True] for title in (
        "מה אפשר לכתוב כאן", "ה-RTL מטופל ביסודיות, כולל מקרי קצה", "✨ מטקסט מבולגן למסמך מסודר עם AI",
        "איפה הטקסט שלכם נשמר", "לשמור את המסמכים לאורך זמן")], state
    assert state["folded"] == [["מה זה אומר בפועל?", False]], state

    for selector in (".split-preview-canvas", ".cm-scroller"):
        page.evaluate("() => { document.body.scrollTop = 0; }")
        # הצד שגוללים בו הוא המוביל, כמו אצל משתמש. ומגיעים לסוף רק כשהתרשימים שבסוף ההדגמה צוירו: כל אחד מאריך את התצוגה.
        sync.lead(page, selector)
        page.wait_for_function(
            "(s) => { const e = document.querySelector(s), end = e.scrollHeight - e.clientHeight; const there = end > 0 && e.scrollTop >= end - 1;"
            " e.scrollTop = e.scrollHeight;"
            " return there && (s === '.cm-scroller' || document.querySelectorAll('.mermaid-diagram > svg').length === 3); }",
            arg=selector, polling=200, timeout=20000,
        )
        box = page.locator(selector).bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        for _ in range(5):
            page.mouse.wheel(0, 300)
            page.wait_for_timeout(50)
        page.wait_for_function("() => document.body.scrollTop > 0", timeout=5000)


PANEL_HEIGHTS = """() => {
  const h = (s) => Math.round(document.querySelector(s).getBoundingClientRect().height);
  return {panels: h('.split-panels'), editor: h('.codemirror-container'), preview: h('.split-preview-canvas')};
}"""


def test_an_empty_document_keeps_the_panels_full_height(session):
    """אחרי "ניקוי" העורך והתצוגה נשארים בגובה שלהם. עד התיקון הגובה נקבע לפי אורך התוכן, ומסמך ריק כיווץ אותם
    (נמדד: העורך מ-459px ל-179px)."""
    session.open()
    page = session.page
    before = page.evaluate(PANEL_HEIGHTS)
    page.once("dialog", lambda d: d.accept())
    page.click('[data-md-editor-action="clear"]')
    assert session.editor_text() == ""
    page.wait_for_timeout(600)
    assert page.evaluate(PANEL_HEIGHTS) == before, before


LONG_DOC = "# התחלה\n\n" + "\n\n".join(f"פסקה {i}" for i in range(150)) + "\n\n# סוף\n"

#: הדבקה כמו של הדפדפן: אירוע ``paste`` עם הטקסט בלוח, שה-handler של CodeMirror קורא.
PASTE = """(text) => {
  const dt = new DataTransfer();
  dt.setData('text/plain', text);
  document.querySelector('.cm-content').dispatchEvent(
    new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
}"""

SCROLL_STATE = """() => {
  const v = window.editorManager.cmInstance;
  const canvas = document.querySelector('.split-preview-canvas');
  return {head: v.state.selection.main.head, editorTop: Math.round(document.querySelector('.cm-scroller').scrollTop),
          previewTop: Math.round(canvas.scrollTop), previewScrolls: canvas.scrollHeight > canvas.clientHeight};
}"""


def test_pasting_over_the_whole_document_shows_its_start(session):
    """הדבקה שמחליפה את כל המסמך משאירה את העורך ואת התצוגה בתחילת המסמך. עד התיקון הסמן נשאר בסוף מה שהודבק,
    והעורך גלל אליו, בזמן שהתצוגה הייתה בראש המסמך. הדבקה לתוך טקסט קיים לא משתנה: הסמן אחרי מה שהודבק.
    """
    session.open()
    page = session.page
    page.evaluate("() => { document.querySelector('.split-preview-canvas').scrollTop = 200; }")
    page.evaluate(
        "() => { const v = window.editorManager.cmInstance; v.focus();"
        " v.dispatch({selection: {anchor: 0, head: v.state.doc.length}}); }"
    )
    page.evaluate(PASTE, LONG_DOC)
    _wait_preview_text(page, "פסקה 149")
    state = page.evaluate(SCROLL_STATE)
    assert state["previewScrolls"], "התנאי של הבדיקה: המסמך ארוך מהתצוגה"
    assert state["head"] == 0 and state["editorTop"] == 0 and state["previewTop"] == 0, state

    page.evaluate("() => window.editorManager.cmInstance.dispatch({selection: {anchor: 10}})")
    page.evaluate(PASTE, "הודבק")
    assert page.evaluate(SCROLL_STATE)["head"] == 10 + len("הודבק")


def test_there_is_no_divider_and_a_swipe_does_not_resize_the_panels(browser):
    """בין העורך לתצוגה אין יותר קו גרירה. עד התיקון, אחרי גרירה אחת במגע, הגרירה הסתיימה ב-``pointercancel``,
    מאזין התזוזה נשאר רשום, וכל גלילה אחר כך שינתה את רוחב הפאנלים. הבדיקה עושה את מה שהמשתמש עשה, במגע אמיתי:
    לחיצה ממושכת וגרירה על הגבול בין הפאנלים, ואחריה החלקה אנכית בתצוגה."""
    b, client = browser
    s = Session(b, client, width=1100, height=760, mobile=True)
    try:
        s.open()
        page = s.page
        page.evaluate(
            "() => document.getElementById('livePreviewRoot').scrollIntoView({block: 'start'})"
        )
        assert not page.evaluate("() => !!document.querySelector('.split-resizer')")
        width = "() => Math.round(document.querySelector('.split-panel--editor').getBoundingClientRect().width)"
        geo = page.evaluate(
            """() => { const e = document.querySelector('.split-panel--editor').getBoundingClientRect();
          const p = document.querySelector('.split-panel--preview').getBoundingClientRect();
          return {seam: (e.left + p.right) / 2, y: e.top + e.height / 2, previewX: p.left + p.width / 2}; }"""
        )
        before = page.evaluate(width)
        cdp = s.ctx.new_cdp_session(page)

        def touch(kind, x=0, y=0):
            points = [] if kind == "touchEnd" else [{"x": x, "y": y, "id": 1}]
            cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

        x, y = geo["seam"], geo["y"]
        touch("touchStart", x, y)
        page.wait_for_timeout(600)
        for i in range(1, 8):
            touch("touchMove", x - 15 * i, y)
        touch("touchEnd")
        x = geo["previewX"]
        touch("touchStart", x, y + 100)
        for i in range(1, 10):
            touch("touchMove", x + 4 * i, y + 100 - 30 * i)
        touch("touchEnd")
        page.wait_for_timeout(300)
        assert page.evaluate(width) == before
    finally:
        s.close()


#: עוגנים מפורשים סביב H5/H6, שהתצוגה מרנדרת כפסקה: בשורה שלפני ``#####``, בתוך שורת ``######``, ובכותרת שאחריהן.
ANCHORS_AROUND_H5 = (
    '# ראשית\n\n<a id="before5"></a>\n##### עמוקה\n\n###### שישית <a id="inline6"></a>\n\n'
    '## יעד <a id="target"></a>\n\n## הבאה\n'
)

#: על מה נחת כל עוגן — הטקסט של האלמנט שאחרי יעד העוגן — והאם תגית ``<a`` נשארה כטקסט.
ANCHOR_LANDING = """(root) => {
  const land = (id) => { const a = document.getElementById(id);
    return a && a.nextElementSibling ? a.nextElementSibling.textContent.replace('¶', '').trim() : null; };
  return {before5: land('before5'), inline6: land('inline6'), target: land('target'),
    tagAsText: document.querySelector(root).textContent.includes('<a ')};
}"""


def test_an_anchor_after_an_h5_lands_on_its_own_heading(session):
    """עוגן מפורש (``<a id>``) מוחל על היעד לפי המספר הסידורי שלו. בתצוגה החיה ``#####`` הוא פסקה, מסומנת ברמה
    שבה נכתבה, ונשארת יעד (``ANCHOR_TARGETS`` ב-``md-anchors.js``): עוגן בשורה שלפניה או בתוכה נוחת עליה, והעוגן
    של "יעד" נוחת על "יעד". שתי טעויות קודמות: כשהחילוץ ספר את ``#####`` ככותרת, העוגן של "יעד" הוחל על הכותרת
    שאחריה; וכשדילג עליה, עוגן שלפניה עבר לכותרת הבאה ותגית בתוכה נשארה בטקסט."""
    session.open()
    page = session.page
    _set_editor(page, ANCHORS_AROUND_H5)
    _wait_preview_text(page, "הבאה")
    assert page.evaluate(ANCHOR_LANDING, "[data-preview-canvas]") == {
        "before5": "##### עמוקה",
        "inline6": "###### שישית",
        "target": "יעד",
        "tagAsText": False,
    }


def test_inserting_an_alert_names_it_in_hebrew(session):
    """אחרי הוספת התראה מהתפריט, ההודעה בשורת העורך קוראת לה בשם שלה במסמך ("הערה"), כמו התפריט —
    ``getTemplateLabel`` ב-``markdown-toolbar.js`` לוקח אותו מ-``ADMONITION_TITLES``."""
    session.open()
    page = session.page
    page.evaluate(
        "() => { const v = window.editorManager.cmInstance;"
        " v.dispatch({selection: {anchor: v.state.doc.length}}); v.focus(); }"
    )
    page.click('[data-md-action="toggle-submenu"]')
    page.click('[data-md-insert="alert:note"]')
    page.wait_for_function(
        "document.querySelector('.editor-info-status').textContent.includes('הוזרק')", timeout=5000
    )
    status = page.evaluate("() => document.querySelector('.editor-info-status').textContent.trim()")
    assert status == "הוזרק: התראה - הערה", status
    assert "::: note" in session.editor_text()


#: הכפתורים "בטל" ו"בצע שוב" בשורת העורך — הסדר בקבוצה, המצב, השם, וכיוון האייקון.
HISTORY_BUTTONS = """() => {
  const group = document.querySelector('.editor-clipboard-actions');
  const undo = group.querySelector('.btn-editor-undo');
  const redo = group.querySelector('.btn-editor-redo');
  const kind = (b) => ['undo', 'redo', 'select'].find((k) => b.classList.contains('btn-editor-' + k)) || b.className;
  const view = window.editorManager.cmInstance;
  const active = document.activeElement;
  return {
    order: [...group.querySelectorAll('button')].slice(0, 3).map(kind),
    undoDisabled: undo.disabled, redoDisabled: redo.disabled,
    text: undo.textContent.trim() + redo.textContent.trim(),
    names: [undo.getAttribute('aria-label'), redo.getAttribute('aria-label')],
    titles: [undo.title, redo.title],
    icons: [undo, redo].map((b) => getComputedStyle(b.querySelector('i')).transform),
    undoIsRightOfRedo: undo.getBoundingClientRect().left > redo.getBoundingClientRect().left,
    editorFocused: view.hasFocus,
    focused: active === document.body ? 'body' : (active.className || active.tagName),
  };
}"""

#: ``scaleX(-1)`` — תמונת ראי.
MIRRORED = "matrix(-1, 0, 0, 1, 0, 0)"


def test_undo_and_redo_buttons_walk_the_editor_history(session):
    """הכפתורים "בטל" ו"בצע שוב" — אייקון בלי טקסט, בתחילת השורה של "בחר הכל", והחצים בתמונת ראי: בעמוד מימין
    לשמאל "אחורה" הוא ימינה. הם עובדים על ההיסטוריה של העורך עצמו, אותה ש-Ctrl+Z מפעיל: הכפתור מבטל הקלדה
    מהמקלדת, ו-Ctrl+Z מבטל את מה שהכפתור ביצע שוב. וכל כפתור מושבת כשאין לו מה לעשות."""
    session.open()
    page = session.page
    state = page.evaluate(HISTORY_BUTTONS)
    assert state["order"] == ["undo", "redo", "select"], state
    assert state["text"] == "" and state["names"] == ["בטל", "בצע שוב"], state
    assert state["titles"] == ["בטל (Ctrl+Z)", "בצע שוב (Ctrl+Y)"], state
    assert state["icons"] == [MIRRORED, MIRRORED] and state["undoIsRightOfRedo"], state
    assert state["undoDisabled"] and state["redoDisabled"], "בעורך שרק נטען אין מה לבטל"

    before = session.editor_text()
    page.evaluate(
        "() => { const v = window.editorManager.cmInstance; v.focus();"
        " v.dispatch({selection: {anchor: v.state.doc.length}}); }"
    )
    page.keyboard.type(" הוקלד")
    typed = session.editor_text()
    assert typed == before + " הוקלד"
    state = page.evaluate(HISTORY_BUTTONS)
    assert not state["undoDisabled"] and state["redoDisabled"], state

    page.click(".btn-editor-undo")
    assert session.editor_text() == before
    state = page.evaluate(HISTORY_BUTTONS)
    assert state["undoDisabled"] and not state["redoDisabled"], state

    page.click(".btn-editor-redo")
    assert session.editor_text() == typed
    state = page.evaluate(HISTORY_BUTTONS)
    assert not state["undoDisabled"] and state["redoDisabled"], state

    page.evaluate("() => window.editorManager.cmInstance.focus()")
    page.keyboard.press("Control+Z")
    assert session.editor_text() == before, "Ctrl+Z ביטל את מה שהכפתור ביצע שוב — אותה היסטוריה"
    assert not session.errors, session.errors


def test_tapping_undo_leaves_the_focus_where_it_was(browser):
    """בטאבלט: נגיעה ב"בטל" לא מכניסה את הסמן לעורך (זה היה פותח מקלדת), ואם הסמן כבר בעורך — הוא נשאר שם,
    והמקלדת לא נסגרת. גם הכפתור עצמו לא לוקח את הפוקוס."""
    b, client = browser
    s = Session(b, client, width=1000, height=700, mobile=True)
    try:
        s.open()
        page = s.page
        before = s.editor_text()
        s.append("\nנוסף")
        page.tap(".btn-editor-undo")
        state = page.evaluate(HISTORY_BUTTONS)
        assert s.editor_text() == before
        assert state["focused"] == "body" and not state["editorFocused"], state

        page.evaluate("() => window.editorManager.cmInstance.focus()")
        s.append("\nשוב")
        page.tap(".btn-editor-undo")
        state = page.evaluate(HISTORY_BUTTONS)
        assert s.editor_text() == before
        assert state["editorFocused"], state
    finally:
        s.close()


def test_the_editor_buttons_stay_on_one_line_on_a_tablet(browser):
    """הכפתורים "בטל" ו"בצע שוב" לא שוברים את שורת הכפתורים לשתי שורות ברוחב של טאבלט. כשנוספו, לצד התווית
    "קיצורי מקלדת זמינים", "הדבק" ירד לשורה שנייה ברוחב 1024 עד 1180, והעורך התקצר ב-16px (נמדד). התווית
    הוסרה."""
    b, client = browser
    s = Session(b, client, width=1024, height=900)
    try:
        s.open()
        page = s.page
        # לפי המרכז האנכי של הכפתורים, ולא לפי הילדים של הקבוצה: הכפתורים יושבים בשתי יחידות
        # (``.editor-clip-head``, ``.editor-clip-tail``), והן מיושרות לאמצע השורה
        lines = (
            "() => new Set([...document.querySelectorAll('.editor-clipboard-actions button')]"
            ".map((b) => { const r = b.getBoundingClientRect(); return Math.round(r.top + r.height / 2); })).size"
        )
        for width in (1024, 1180):
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_timeout(100)
            assert page.evaluate(lines) == 1, width
    finally:
        s.close()


#: הלשוניות "עורך" / "תצוגה חיה": הכיתוב, אם הן מוצגות, ואיך כל אחת מסומנת.
PHONE_TABS = """() => [...document.querySelectorAll('.split-tabs [role=tab]')].map((t) => {
  const s = getComputedStyle(t);
  return {text: t.textContent.trim(), shown: !!t.offsetParent, selected: t.getAttribute('aria-selected') === 'true',
          weight: s.fontWeight, underline: s.boxShadow.includes('inset') && s.boxShadow.startsWith(s.color)};
})"""


def test_on_a_phone_the_tabs_come_only_with_the_preview(browser):
    """בטלפון יש לשוניות "עורך" / "תצוגה חיה" (עד נובמבר 2026: "תצוגה"), והן מוצגות רק כשהתצוגה החיה דלוקה —
    כשהיא כבויה יש רק עורך, ו"תצוגה" פתחה פאנל ריק. הנבחרת מודגשת, עם קו תחתון בצבע הטקסט שלה. הניגודיות בכל
    ערכה נמדדת ב-``tests/test_edit_page_frame_browser.py``, שם אפשר להחליף ערכה; כאן העמוד בערכה הציבורית.

    הכפתור שמכבה את התצוגה מוסתר בטלפון כל עוד היא דלוקה, כי הלשוניות עושות את המעבר. הוא חוזר כשהיא כבויה — מקיצור
    מקלדת, או מטלפון שכיבו בו אותה לרוחב וסובבו חזרה — כי אז אין לשוניות, ובלעדיו לא הייתה דרך להגיע לתצוגה.
    """
    b, client = browser
    s = Session(b, client, width=390, height=844, mobile=True)
    toggle = '[data-action="toggle-live-preview"]'
    try:
        s.open(wait_preview=False)
        page = s.page
        tabs = page.evaluate(PHONE_TABS)
        assert [t["text"] for t in tabs] == ["עורך", "תצוגה חיה"], tabs
        assert [t["shown"] for t in tabs] == [True, True], tabs
        assert [(t["selected"], t["weight"], t["underline"]) for t in tabs] == [
            (True, "700", True),
            (False, "400", False),
        ], tabs

        page.tap('.split-tabs [data-panel-target="preview"]')
        tabs = page.evaluate(PHONE_TABS)
        assert [(t["selected"], t["underline"]) for t in tabs] == [
            (False, False),
            (True, True),
        ], tabs

        assert not page.is_visible(toggle)
        page.keyboard.press("Control+Shift+Enter")
        page.wait_for_function(
            "() => !document.getElementById('livePreviewRoot').classList.contains('is-active')"
        )
        assert [t["shown"] for t in page.evaluate(PHONE_TABS)] == [False, False]
        assert page.is_visible(toggle) and page.inner_text(toggle).strip() == "Live Preview"

        page.tap(toggle)
        assert [t["shown"] for t in page.evaluate(PHONE_TABS)] == [True, True]
        assert not page.is_visible(toggle)
    finally:
        s.close()


# --- גלילה מסונכרנת בין העורך לתצוגה (``live-preview-scroll-sync.js``) -----------------------------------------
# המדידה ב-``tests/_scroll_sync_harness.py``. טקסט ההדגמה מתאים לבדיקה: יש בו טבלאות, בלוקי קוד, נוסחאות ותרשימי
# Mermaid, ולכן היחס בין הגובה בעורך לגובה בתצוגה משתנה לאורכו — ובדיקה לפי אחוזים לא הייתה עוברת עליו
# (``proportionalDelta``).

#: הסטייה המותרת בפיקסלים בין שורה לנקודת הקריאה. נמדד על טקסט ההדגמה בחלון 1280x900: עד 1.5px.
SYNC_TOLERANCE_PX = 3


def test_scrolling_the_editor_brings_the_preview_to_the_same_heading(session):
    """שורה של כותרת שמוצבת בנקודת הקריאה של העורך — הכותרת שלה בתצוגה נמצאת בנקודת הקריאה של התצוגה. נבדקת כל
    כותרת שלישית לאורך כל ההדגמה, כולל אחרי בלוקי הקוד, הטבלאות והתרשימים."""
    session.open()
    page = session.page
    sync.install(page)
    lines = sync.headings(page)[::3]
    assert len(lines) >= 10, lines
    sync.lead(page, ".cm-scroller")
    results = {}
    for line in lines:
        sync.place_editor(page, line)
        results[line] = sync.state(page, line)
    off = {line: round(r["previewDelta"], 1) for line, r in results.items() if abs(r["previewDelta"]) > SYNC_TOLERANCE_PX}
    assert off == {}, off
    assert all(abs(r["editorDelta"]) <= SYNC_TOLERANCE_PX for r in results.values()), results
    # התנאי של הבדיקה: בטקסט הזה גלילה לפי אחוזים הייתה מראה כותרת אחרת (נמדד: עד 704px, מול 1.5px של הסנכרון).
    assert max(abs(r["proportionalDelta"]) for r in results.values()) > 60, results
    assert session.errors == []


def test_scrolling_the_preview_brings_the_editor_to_the_same_line(session):
    """ההפך: כותרת שמוצבת בנקודת הקריאה של התצוגה — השורה שלה בעורך בנקודת הקריאה של העורך."""
    session.open()
    page = session.page
    sync.install(page)
    lines = sync.headings(page)[1::3]
    assert len(lines) >= 10, lines
    sync.lead(page, ".split-preview-canvas")
    results = {}
    for line in lines:
        sync.place_preview(page, line)
        results[line] = sync.state(page, line)
    off = {line: round(r["editorDelta"], 1) for line, r in results.items() if abs(r["editorDelta"]) > SYNC_TOLERANCE_PX}
    assert off == {}, off
    assert session.errors == []


def test_the_editor_and_the_preview_start_and_end_together(session):
    """בגלגלת אמיתית: כשהעורך מגיע לסוף, גם התצוגה בסוף; וכשהתצוגה חוזרת להתחלה, גם העורך בהתחלה. בהתאמה לפי
    ראש החלון זה לא היה קורה — הסוף של אחד הצדדים לא היה נראה."""
    session.open()
    page = session.page
    sync.install(page)
    ends = """() => { const sc = window.editorManager.cmInstance.scrollDOM, cv = document.querySelector('[data-preview-canvas]');
      return {editorTop: sc.scrollTop, editorMax: sc.scrollHeight - sc.clientHeight,
              previewTop: cv.scrollTop, previewMax: cv.scrollHeight - cv.clientHeight}; }"""
    assert page.evaluate(ends)["previewTop"] == 0

    sync.lead(page, ".cm-scroller")
    for _ in range(40):
        page.mouse.wheel(0, 1500)
        page.wait_for_timeout(30)
    sync.settle(page, 600)
    s = page.evaluate(ends)
    assert s["editorMax"] > 1000 and abs(s["editorTop"] - s["editorMax"]) <= 1, s
    assert abs(s["previewTop"] - s["previewMax"]) <= 1, s

    # הגלגלת שנשארה אחרי סוף העורך גללה את העמוד אל הטקסט שמתחתיו (``test_the_text_below_the_editor_is_open_...``), והתצוגה
    # כבר לא מתחת לעכבר
    page.evaluate("() => { document.body.scrollTop = 0; }")
    sync.lead(page, ".split-preview-canvas")
    for _ in range(40):
        page.mouse.wheel(0, -1500)
        page.wait_for_timeout(30)
    sync.settle(page, 600)
    s = page.evaluate(ends)
    assert s["previewTop"] == 0 and s["editorTop"] <= 1, s
    assert session.errors == []


def test_typing_at_the_end_brings_the_preview_to_what_was_written(session):
    """כותבים בסוף המסמך: אחרי שהתצוגה מתרנדרת, היא בסוף, והטקסט החדש נראה בה. קודם התצוגה נשארה במקום שבו הייתה."""
    session.open()
    page = session.page
    page.click(".cm-content")
    page.keyboard.press("Control+End")
    page.keyboard.type("\n\n## כותרת-בסוף-3f9e\n\nפסקה אחרונה\n")
    _wait_preview_text(page, "כותרת-בסוף-3f9e")
    sync.settle(page, 600)
    s = page.evaluate(
        """() => { const cv = document.querySelector('[data-preview-canvas]');
      const h = Array.from(cv.querySelectorAll('h2')).find((e) => e.textContent.includes('כותרת-בסוף-3f9e'));
      const r = h.getBoundingClientRect(), c = cv.getBoundingClientRect();
      const sc = window.editorManager.cmInstance.scrollDOM;
      return {previewTop: cv.scrollTop, previewMax: cv.scrollHeight - cv.clientHeight,
              editorTop: sc.scrollTop, editorMax: sc.scrollHeight - sc.clientHeight,
              visible: r.top >= c.top && r.bottom <= c.bottom}; }"""
    )
    assert s["visible"], s
    # העורך עומד פיקסל מהסוף (CodeMirror גולל אל הסמן), והתצוגה בהתאמה — כמה פיקסלים מהסוף שלה (נמדד: 1 ו-4).
    assert s["previewMax"] > 1000 and s["previewMax"] - s["previewTop"] <= 20, s


def test_the_side_being_scrolled_is_not_pulled_back(session):
    """הצד שהמשתמש גולל נשאר במקום שהוא שם אותו: הגלילה שהמנוע עושה בצד השני לא חוזרת אליו כהד. נמדד אחרי שהכול
    נרגע, פעמיים, כדי לתפוס גם תנודה."""
    session.open()
    page = session.page
    sync.install(page)
    line = sync.headings(page)[12]

    sync.lead(page, ".split-preview-canvas")
    target = page.evaluate(
        "(line) => { const p = window.__syncProbe, cv = p.canvas(); const t = Math.round(p.scrollForReading(cv, p.previewLineY(line)));"
        " cv.scrollTop = t; return cv.scrollTop; }",
        line,
    )
    sync.settle(page, 700)
    first = page.evaluate("() => document.querySelector('[data-preview-canvas]').scrollTop")
    sync.settle(page, 400)
    second = page.evaluate("() => document.querySelector('[data-preview-canvas]').scrollTop")
    assert first == target and second == target, (target, first, second)
    assert page.evaluate("() => window.editorManager.cmInstance.scrollDOM.scrollTop") > 0, "התנאי: העורך זז אחרי התצוגה"

    sync.lead(page, ".cm-scroller")
    target = page.evaluate("() => { const sc = window.editorManager.cmInstance.scrollDOM; sc.scrollTop = 1500; return sc.scrollTop; }")
    sync.settle(page, 700)
    first = page.evaluate("() => window.editorManager.cmInstance.scrollDOM.scrollTop")
    sync.settle(page, 400)
    second = page.evaluate("() => window.editorManager.cmInstance.scrollDOM.scrollTop")
    assert first == second and abs(first - target) <= 1, (target, first, second)


#: הקונטיינרים בתצוגה (``::: note`` וכו', ו-``::: details``), לפי הסדר במסמך.
CONTAINERS = "[data-preview-canvas] :is(.admonition, details.markdown-details)"


def test_scrolling_the_editor_brings_the_preview_to_each_container(session):
    """שורת הפתיחה של כל קונטיינר (``::: note``, ``::: details``) בנקודת הקריאה של העורך — הכותרת שלו בתצוגה בנקודת
    הקריאה של התצוגה. עד שהקונטיינרים סומנו (``extraBlockTypes`` ב-``md-source-lines-plugin.js``) רק הבלוקים שבתוכם
    היו מסומנים, והכותרת הייתה 14 עד 33px מהמקום (נמדד ב-4.11.2026 על טקסט ההדגמה). כולל ``::: details`` סגור, שנמדד
    בגובה ה-``summary`` שלו."""
    session.open()
    page = session.page
    sync.install(page)
    opens = [i for i, text in enumerate(session.editor_text().split("\n")) if re.match(r"^:::\s*\w", text)]
    assert page.evaluate("(s) => document.querySelectorAll(s).length", CONTAINERS) == len(opens) >= 10, opens
    assert page.evaluate("() => !!document.querySelector('[data-preview-canvas] details.markdown-details:not([open])')"), (
        "התנאי של הבדיקה: בהדגמה יש קיפול סגור"
    )
    sync.lead(page, ".cm-scroller")
    off = {}
    for index, line in enumerate(opens):
        sync.place_editor(page, line)
        r = sync.element_state(page, CONTAINERS, index, line)
        if abs(r["previewDelta"]) > SYNC_TOLERANCE_PX or abs(r["editorDelta"]) > SYNC_TOLERANCE_PX:
            off[line] = (round(r["editorDelta"], 1), round(r["previewDelta"], 1))
    assert off == {}, off
    assert session.errors == []


#: מעכב את ``mermaid.render`` עד ``window.__releaseMermaid()``: כך הרינדור של התצוגה נעצר אחרי שהתוכן הוחלף, ב-
#: ``await`` של ``enhance`` — החלון שבו הגלילה המסונכרנת חייבת לחכות.
HOLD_MERMAID = """() => {
  const original = window.mermaid.render.bind(window.mermaid);
  const pending = [];
  let hold = true;
  window.mermaid.render = (...args) => (hold
    ? new Promise((resolve, reject) => pending.push(() => original(...args).then(resolve, reject)))
    : original(...args));
  window.__mermaidPending = () => pending.length;
  window.__releaseMermaid = () => { hold = false; pending.splice(0).forEach((run) => run()); };
}"""


def _open_with_a_diagram_beside_the_reader(session):
    """ההדגמה עם תרשים שמתחיל לפני הכותרת השישית, ו-Mermaid כבר טעון. הרינדור מחכה רק לתרשים שליד החלון
    (``drawOnApproach`` ב-``live-preview.js``), והתרשימים של ההדגמה עצמה יושבים בתחתית. מחזיר את שורות הכותרות."""
    session.open()
    page = session.page
    sync.install(page)
    page.evaluate("() => window.loadMermaid()")
    lines = session.editor_text().split("\n")
    at = sync.headings(page)[5]
    _set_editor(page, "\n".join([*lines[:at], "```mermaid", "flowchart LR", "    A --> B", "```", "", *lines[at:]]))
    poll(page, f"() => document.querySelectorAll('[data-preview-canvas] .mermaid-diagram').length === "
               f"{session.editor_text().count('```mermaid')}", "התצוגה של המסמך עם התרשים")
    headings = sync.headings(page)
    sync.lead(page, ".cm-scroller")
    sync.place_editor(page, headings[5])
    poll(page, "() => !!document.querySelector('[data-preview-canvas] .mermaid-diagram svg')", "התרשים צויר")
    sync.settle(page, 400)
    return headings


def test_a_scroll_while_the_preview_renders_waits_for_the_render(session):
    """גלילה בעורך בזמן שהתצוגה באמצע רינדור — התוכן כבר הוחלף, והתרשימים עוד לא — לא מזיזה את התצוגה: נקודות ההתאמה
    של הרינדור הקודם כבר לא תואמות למה שמוצג, ושל החדש עוד לא סופיות. כשהרינדור מסתיים, התצוגה מגיעה למקום שהעורך
    עומד בו. עד התיקון התצוגה זזה באמצע לפי מה שנמדד ברגע הזה."""
    second = _open_with_a_diagram_beside_the_reader(session)[18]
    page = session.page
    page.evaluate(HOLD_MERMAID)
    session.append("\n")
    page.wait_for_function("() => window.__mermaidPending() > 0", timeout=10000)
    before = page.evaluate("() => document.querySelector('[data-preview-canvas]').scrollTop")

    sync.place_editor(page, second)
    sync.settle(page, 400)
    during = page.evaluate("() => document.querySelector('[data-preview-canvas]').scrollTop")
    assert page.evaluate("() => window.__mermaidPending() > 0"), "התנאי של הבדיקה: הרינדור עדיין מחכה לתרשים"
    assert during == before, (before, during)

    page.evaluate("() => window.__releaseMermaid()")
    page.wait_for_function(
        "document.querySelector('[data-preview-status]').dataset.state === 'ready'", timeout=30000
    )
    sync.settle(page, 500)
    r = sync.state(page, second)
    assert abs(r["previewDelta"]) <= SYNC_TOLERANCE_PX, r
    assert session.errors == []


def test_a_render_overtaken_by_a_newer_one_does_not_take_over(session):
    """רינדור שחיכה לתרשים, ובינתיים התחיל ונגמר רינדור חדש — לא שומר את התוצאות שלו כשהוא מסתיים: התוכן בתצוגה כבר
    של החדש. עד התיקון הרינדור הישן הדליק את הגלילה המסונכרנת עם מספר השורות שלו — ואז התצוגה לא הגיעה לסוף כשהעורך
    בסוף — והחזיר לצ'קבוקסים את הטקסט הישן."""
    _open_with_a_diagram_beside_the_reader(session)
    page = session.page
    page.evaluate(HOLD_MERMAID)
    session.append("\n")
    page.wait_for_function("() => window.__mermaidPending() > 0", timeout=10000)

    lines = session.editor_text().split("\n")
    drawn = lines.index("```mermaid")
    short = "\n".join([*lines[:drawn], *lines[drawn + 5:125]]) + "\n"
    assert "```mermaid" not in short, "התנאי של הבדיקה: בטקסט החדש אין תרשים, ולכן הרינדור שלו לא מחכה"
    page.evaluate(
        "(t) => { const v = window.editorManager.cmInstance; v.dispatch({changes: {from: 0, to: v.state.doc.length, insert: t}}); }",
        short,
    )
    # הרינדור של הטקסט החדש הסתיים: אין בתצוגה מקום לתרשים (של הרינדור הישן), והתצוגה מעודכנת.
    page.wait_for_function(
        "() => !document.querySelector('[data-preview-canvas] .mermaid-diagram')"
        " && document.querySelector('[data-preview-status]').dataset.state === 'ready'",
        timeout=20000,
    )
    page.evaluate("() => window.__releaseMermaid()")
    sync.settle(page, 800)

    assert page.evaluate("() => window.livePreviewController.state.taskSourceContent") == session.editor_text()

    sync.lead(page, ".cm-scroller")
    for _ in range(20):
        page.mouse.wheel(0, 1500)
        page.wait_for_timeout(30)
    sync.settle(page, 600)
    s = page.evaluate(
        """() => { const sc = window.editorManager.cmInstance.scrollDOM, cv = document.querySelector('[data-preview-canvas]');
      return {editorTop: sc.scrollTop, editorMax: sc.scrollHeight - sc.clientHeight,
              previewTop: cv.scrollTop, previewMax: cv.scrollHeight - cv.clientHeight}; }"""
    )
    assert s["editorMax"] > 500 and abs(s["editorTop"] - s["editorMax"]) <= 1, s
    assert abs(s["previewTop"] - s["previewMax"]) <= 1, s
    assert session.errors == []


def test_a_text_that_went_back_while_a_diagram_was_drawn_is_shown_again(session):
    """הקלדה, ובזמן שהתרשים של הטקסט החדש מצויר — ביטול שלה. התצוגה כבר החליפה את התוכן, ולכן "הטקסט הזה כבר מוצג" לא נכון:
    עד דצמבר 2026 הרינדור של הביטול דולג, ובתצוגה נשאר הטקסט שבוטל."""
    _open_with_a_diagram_beside_the_reader(session)
    page = session.page
    original = session.editor_text()
    page.evaluate(HOLD_MERMAID)
    session.append("\nשורה-שתבוטל\n")
    page.wait_for_function("() => window.__mermaidPending() > 0", timeout=10000)
    turn = page.evaluate("() => window.livePreviewController.state.fetchTurn")
    _set_editor(page, original)
    page.wait_for_function(f"() => window.livePreviewController.state.fetchTurn > {turn}", timeout=10000)
    assert page.evaluate("() => window.__mermaidPending()") > 0, "התנאי של הבדיקה: הביטול הגיע בזמן שהתרשים עוד מצויר"
    page.evaluate("() => window.__releaseMermaid()")
    page.wait_for_function(
        "document.querySelector('[data-preview-status]').dataset.state === 'ready'", timeout=30000
    )
    sync.settle(page, 500)
    assert "שורה-שתבוטל" not in page.inner_text("[data-preview-canvas]")
    assert page.evaluate("() => window.livePreviewController.state.taskSourceContent") == original


# ---------------------------------------------------------------------------
# השטח המת סביב העורך (27.12.2026)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("radius", [1, 14])
@pytest.mark.parametrize("preview", [True, False], ids=["preview", "editor-only"])
def test_a_touch_in_the_dead_area_around_the_public_editor_stays_out_of_it(browser, preview, radius):
    """נגיעה בשטח הריק שלצד העורך הכניסה את הסמן אליו ופתחה מקלדת: כשהתצוגה דלוקה מימין, וכשהיא כבויה משני הצדדים.
    המנגנון והתיקון משותפים לעמודי העריכה (``test_a_touch_in_the_dead_area_around_the_editor_stays_out_of_it``)."""
    b, client = browser
    s = Session(b, client, width=1000, height=620, mobile=True)
    try:
        s.open()
        if not preview:
            s.page.tap('[data-action="toggle-live-preview"]')
            s.page.wait_for_function("!document.getElementById('livePreviewRoot').classList.contains('is-active')")
        assert_the_dead_area_is_sealed(s.page, radius)
    finally:
        s.close()


def test_the_public_editor_has_no_line_numbers_button(session):
    """בעורך הציבורי אין פס, ולכן הכפתור לא נבנה בכלל, והשורה לא מקבלת עטיפה."""
    session.open()
    assert session.page.evaluate("() => document.querySelectorAll('.btn-editor-gutter, .editor-switcher-edge').length") == 0
