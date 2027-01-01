"""עמודי העורך טוענים ומרנדרים רק את מה שרואים: המנוע של התצוגה, Mermaid, כל תרשים, והחבילה של CodeMirror.

**מה היה.** ``md_preview.bundle.js`` החזיק גם את Mermaid, וירד ורץ בכל כניסה לעורך הציבורי. בטלפון התצוגה מוסתרת מאחורי
לשונית, ובכל זאת כל המסמך רונדר ושלושת התרשימים של ההדגמה צוירו; במסך רחב הם צוירו מיד אף שהם בתחתית. והחבילה של CodeMirror
ירדה מחדש בכל כניסה, כי ה-``?v=`` שלה היה השעה.

**למה שרת אמיתי ולא ``route``.** ``route`` של Playwright מכבה את המטמון של הדפדפן, וחלק מהטענות כאן הן בדיוק עליו. לכן האפליקציה
רצה על ``127.0.0.1``, עם הכותרות האמיתיות (כולל CSP — ולכן דוגמים עם ``poll``), והבקשות נרשמות **בצד השרת**: בקשה שלא הגיעה
אליו נענתה מהמטמון. אתרים אחרים (גופנים, אייקונים) לא נפתרים, כדי שהטסט לא ייגע ברשת.

מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``).
"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

import _scroll_sync_harness as sync  # noqa: E402
from _browser_harness import poll  # noqa: E402

ENGINE = "/static/js/md_preview.bundle.js"
MERMAID = "/static/js/mermaid.bundle.js"
CODEMIRROR = "/static/js/codemirror.local.js"
DOCUMENT = "/document-under-test"

THEME = {"id": "everforest_dark", "name": "E", "description": "", "colors": {"--bg-primary": "#2d353b"},
         "syntax_css": "", "syntax_colors": {}, "is_featured": False}

DIAGRAM = "```mermaid\nflowchart LR\n    A[התחלה] --> B[סוף]\n```\n"
#: הסטייה המותרת בין שורה לנקודת הקריאה של התצוגה — כמו ב-``tests/test_markdown_editor_browser.py``.
SYNC_TOLERANCE_PX = 3

STATUS = "() => document.querySelector('[data-preview-status]').dataset.state"
READY = "() => document.querySelector('[data-preview-status]').dataset.state === 'ready'"
EDITOR_UP = "() => !!(window.editorManager && window.editorManager.cmInstance)"
DRAWN = "() => document.querySelectorAll('[data-preview-canvas] .mermaid-diagram > svg').length"


class Site:
    """האפליקציה על שרת אמיתי, עם יומן של הבקשות. ``refuse`` — נתיבים שמקבלים 503; ``hold`` — נתיבים שמחכים לשחרור."""

    def __init__(self, app, document: str):
        self.app, self.document = app, document.encode("utf-8")
        self.requests: list[str] = []
        self.refuse: set[str] = set()
        self.hold: dict[str, threading.Event] = {}

    def __call__(self, environ, start_response):
        path = environ["PATH_INFO"]
        self.requests.append(path)
        gate = self.hold.get(path)
        if gate is not None:
            gate.wait(20)
        if path in self.refuse:
            start_response("503 Service Unavailable", [("Content-Type", "text/plain")])
            return [b""]
        if path == DOCUMENT:
            start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
            return [self.document]
        return self.app(environ, start_response)

    def count(self, path: str) -> int:
        return self.requests.count(path)


def _document_page(wa, markdown: str) -> str:
    """תצוגת המסמך, מהתבנית האמיתית ובלי מסד."""
    from flask import render_template, session

    user = {"id": 1, "first_name": "x", "username": "x"}
    with wa.app.test_request_context("/md/1"):
        session["user_id"] = 1
        session["user_data"] = user
        return render_template(
            "md_preview.html", user=user, file={"id": "1", "file_name": "doc.md", "language": "markdown"},
            md_code=markdown, bot_username="x", can_save_shared=False, is_admin=False,
        )


@pytest.fixture(scope="module")
def running(chromium_executable):
    import webapp.app as wa
    from werkzeug.serving import make_server

    def no_db(*_args, **_kwargs):
        raise RuntimeError("no database in this test")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(wa, "_get_shared_theme_cached", lambda theme_id: dict(THEME) if theme_id == THEME["id"] else None)
        patch.setattr(wa, "get_db", no_db)
        site = Site(wa.app, _document_page(wa, "# כותרת\n\nמסמך בלי תרשים, עם `קוד`.\n"))
        httpd = make_server("127.0.0.1", 0, site, threaded=True)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                options = {"args": ["--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"]}
                if chromium_executable:
                    options["executable_path"] = chromium_executable
                try:
                    browser = pw.chromium.launch(**options)
                except Exception as exc:  # כשל חולף בהרמה, אחרי שהשער כבר אמר שיש דפדפן
                    pytest.skip(f"Chromium לא עלה: {exc}")
                try:
                    yield SimpleNamespace(site=site, browser=browser, base=f"http://127.0.0.1:{httpd.server_port}", wa=wa)
                finally:
                    browser.close()
        finally:
            for gate in site.hold.values():
                gate.set()
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)


@pytest.fixture
def visit(running):
    """פותח עמוד בהקשר דפדפן חדש (מטמון ריק). ``draft`` — הטקסט שבעורך בכניסה."""
    contexts = []
    running.site.requests.clear()
    running.site.refuse.clear()
    running.site.hold.clear()

    def open_page(path="/markdown-editor", *, phone=False, draft=None):
        size = {"width": 390, "height": 844} if phone else {"width": 1280, "height": 900}
        ctx = running.browser.new_context(viewport=size, is_mobile=phone, has_touch=phone, accept_downloads=True)
        contexts.append(ctx)
        if draft is not None:
            stored = json.dumps(json.dumps({"code": draft, "savedAt": 1}))
            ctx.add_init_script(
                "if (!localStorage.getItem('markdownEditorDraft.v1'))"
                f" localStorage.setItem('markdownEditorDraft.v1', {stored});"
            )
        page = ctx.new_page()
        page.errors = []
        page.on("pageerror", lambda exc: page.errors.append(str(exc)))
        # לא עד ``load``: המנוע נטען כתגית שנוספה מהקוד, והיא מעכבת אותו — גם כשהבדיקה מחזיקה אותה בכוונה
        page.goto(running.base + path, wait_until="domcontentloaded")
        return page

    yield open_page
    for gate in running.site.hold.values():
        gate.set()
    for ctx in contexts:
        ctx.close()


def _type_at_end(page, text: str) -> None:
    page.evaluate(
        "(t) => { const v = window.editorManager.cmInstance; v.dispatch({changes: {from: v.state.doc.length, insert: t}}); }",
        text,
    )


def _show_preview(page) -> None:
    page.tap('.split-tabs [data-panel-target="preview"]')
    poll(page, READY, "התצוגה מוכנה אחרי המעבר ללשונית")


def _scroll_preview_to_the_end(page) -> None:
    page.evaluate("() => { const c = document.querySelector('[data-preview-canvas]'); c.scrollTop = c.scrollHeight; }")


def _bring_near(page, holder: int, gap: int) -> None:
    """גולל עד שהמקום של התרשים ה-``holder`` נמצא ``gap`` פיקסלים מתחת לחלון שלו: התצוגה במסך רחב, והעמוד (``body``) בטלפון,
    ששם התצוגה גבוהה כמו המסמך ולא נגללת בתוך עצמה."""
    page.evaluate(
        """([n, gap]) => {
          const canvas = document.querySelector('[data-preview-canvas]');
          const inside = canvas.scrollHeight > canvas.clientHeight + 1;
          const bottom = inside ? Math.min(canvas.getBoundingClientRect().bottom, innerHeight) : innerHeight;
          const box = document.querySelectorAll('[data-preview-canvas] .mermaid-diagram')[n].getBoundingClientRect();
          (inside ? canvas : document.body).scrollTop += box.top - bottom - gap;
        }""",
        [holder, gap],
    )


def _fetch_turn(page) -> int:
    """כמה פעמים העדכון של התצוגה כבר התחיל (``fetchPreview`` ב-``live-preview.js``)."""
    return page.evaluate("() => window.livePreviewController.state.fetchTurn")


# --- בטלפון: העורך קודם ---------------------------------------------------------------------------------------------


def test_on_a_phone_the_engine_only_downloads_and_the_tab_builds_the_preview(running, visit):
    """בכניסה העורך עולה, והקובץ של המנוע יורד ברקע בלי לרוץ. המעבר ללשונית בונה את התצוגה — ולא מוריד את הקובץ שוב."""
    page = visit(phone=True)
    poll(page, EDITOR_UP, "העורך עלה")
    poll(page, "() => performance.getEntriesByType('resource').some((r) => r.name.includes('md_preview.bundle.js')"
               " && r.responseEnd > 0)", "ההורדה השקטה הסתיימה")
    page.wait_for_timeout(500)
    state = page.evaluate(
        """() => ({ran: typeof window.markdownit, headings: document.querySelectorAll('[data-preview-canvas] h1').length,
                   tabs: getComputedStyle(document.querySelector('.split-tabs')).display})"""
    )
    assert state == {"ran": "undefined", "headings": 0, "tabs": "flex"}, state
    assert running.site.count(ENGINE) == 1 and running.site.count(MERMAID) == 0, running.site.requests
    _type_at_end(page, "\nנכתב לפני המעבר\n")

    _show_preview(page)
    shown = page.evaluate(
        """() => { const c = document.querySelector('[data-preview-canvas]');
          return {headings: c.querySelectorAll('h1').length, math: c.querySelectorAll('.katex').length,
                  typed: c.textContent.includes('נכתב לפני המעבר')}; }"""
    )
    assert shown["headings"] >= 1 and shown["math"] >= 1 and shown["typed"], shown
    assert running.site.count(ENGINE) == 1, "המעבר ללשונית הוריד את המנוע פעם שנייה"
    assert page.errors == []


def test_typing_while_the_preview_is_hidden_renders_nothing_until_it_is_shown(running, visit):
    page = visit(phone=True, draft="# ראשון\n")
    poll(page, EDITOR_UP, "העורך עלה")
    _show_preview(page)
    page.tap('.split-tabs [data-panel-target="editor"]')
    page.evaluate(
        """() => { window.__renders = 0; const r = window.MarkdownLiveRenderer, original = r.renderWithAnchors;
          r.renderWithAnchors = (...args) => { window.__renders += 1; return original(...args); }; }"""
    )
    _type_at_end(page, "\nשורה חדשה\n")
    page.wait_for_timeout(1200)  # מעבר להשהיה של ההקלדה (500ms ב-``scheduleUpdate``)
    assert page.evaluate("() => window.__renders") == 0, "רונדר בזמן שהתצוגה מוסתרת"

    page.tap('.split-tabs [data-panel-target="preview"]')
    poll(page, "() => document.querySelector('[data-preview-canvas]').textContent.includes('שורה חדשה')", "הטקסט העדכני מוצג")
    assert page.evaluate("() => window.__renders") == 1
    # ובלי שינוי בטקסט, מעבר הלוך ושוב לא מרנדר שוב
    page.tap('.split-tabs [data-panel-target="editor"]')
    page.tap('.split-tabs [data-panel-target="preview"]')
    page.wait_for_timeout(300)
    assert page.evaluate("() => window.__renders") == 1
    assert page.errors == []


def test_turning_the_phone_shows_the_preview_without_a_tap(visit):
    """לרוחב שני הפאנלים מוצגים יחד. הבדיקה היא אם הפאנל מוצג, ולא איזו לשונית נבחרה."""
    page = visit(phone=True, draft="# נכתב לאורך\n")
    poll(page, EDITOR_UP, "העורך עלה")
    assert page.evaluate(STATUS) != "ready"
    page.set_viewport_size({"width": 844, "height": 390})
    poll(page, "() => !!document.querySelector('[data-preview-canvas] h1')", "התצוגה נבנתה אחרי הסיבוב")
    assert page.errors == []


@pytest.mark.parametrize("missing", [None, ENGINE, MERMAID])
def test_a_phone_can_export_without_opening_the_preview(running, visit, missing):
    """הייצוא טוען את המנוע ואת Mermaid בעצמו. כשאחד מהם לא נטען — הודעה, ולא קובץ שבו קוד במקום התרשים."""
    page = visit(phone=True, draft="# מסמך לייצוא\n\n" + DIAGRAM)
    poll(page, EDITOR_UP, "העורך עלה")
    if missing:
        page.wait_for_timeout(600)  # ההורדה השקטה, כדי שהכשל יהיה של הטעינה עצמה
        running.site.refuse.add(missing)
        page.context.new_cdp_session(page).send("Network.clearBrowserCache")
    page.tap("[data-md-editor-export-toggle]")
    button = '[data-md-editor-export-action="download"]'
    if missing:
        page.tap(button)
        poll(page, "() => document.querySelector('[data-md-editor-status]').textContent.includes('ספריית ה-Markdown לא נטענה')",
             "ההודעה על הכשל")
        assert page.is_enabled(button)
        return
    with page.expect_download() as info:
        page.tap(button)
    with open(info.value.path(), encoding="utf-8") as fh:
        exported = fh.read()
    assert "מסמך לייצוא" in exported and 'aria-roledescription="flowchart' in exported
    assert "language-mermaid" not in exported
    assert not page.evaluate("() => !!document.querySelector('[data-preview-canvas] h1')"), "הייצוא רינדר את התצוגה המוסתרת"
    assert page.errors == []


# --- במסך רחב: תרשים מצויר כשמתקרבים אליו -----------------------------------------------------------------------------


@pytest.mark.parametrize("phone", [False, True], ids=["wide", "phone"])
def test_diagrams_below_the_window_wait_until_the_reader_gets_near(running, visit, phone):
    """במסך רחב נגללת התצוגה, ובטלפון נגלל העמוד. בשניהם התרשים מצויר כשמתקרבים אליו: לא בכניסה, ועוד לפני שהוא נראה."""
    page = visit(phone=phone)
    poll(page, EDITOR_UP, "העורך עלה")
    if phone:
        _show_preview(page)
    poll(page, READY, "התצוגה מוכנה")
    page.wait_for_timeout(500)
    waiting = page.evaluate(
        """() => { const found = [...document.querySelectorAll('[data-preview-canvas] .mermaid-diagram')];
          return {total: found.length, drawn: found.filter((d) => d.querySelector('svg')).length,
                  held: found.every((d) => d.getBoundingClientRect().height > 100 && d.hasAttribute('data-source-line')),
                  framed: found.filter((d) => d.closest('.code-block')).length}; }"""
    )
    assert waiting == {"total": 3, "drawn": 0, "held": True, "framed": 0}, waiting
    assert running.site.count(MERMAID) == 0, "Mermaid ירד לפני שהיה תרשים לצייר"

    _bring_near(page, 0, 900)
    page.wait_for_timeout(500)
    assert page.evaluate(DRAWN) == 0 and running.site.count(MERMAID) == 0, "צויר כשהוא עוד רחוק"
    _bring_near(page, 0, 400)
    poll(page, "() => !!document.querySelector('[data-preview-canvas] .mermaid-diagram > svg')", "הראשון צויר לפני שהגיעו אליו")
    for holder in (1, 2):
        _bring_near(page, holder, 400)
        poll(page, f"() => ({DRAWN})() > {holder}", "גם הבא אחריו צויר")
    assert running.site.count(MERMAID) == 1
    assert page.evaluate("() => [...document.querySelectorAll('.mermaid-diagram')].every((d) => !d.style.minHeight)")
    assert page.evaluate("() => !document.querySelector('[data-preview-canvas] .alert-warning')")
    assert page.errors == []


def test_the_two_sides_agree_after_a_diagram_was_drawn_late(visit):
    """תרשים שצויר גבוה מהמקום ששמרנו לו. בלי יישור אחרי הציור, מה שמתחתיו בתצוגה כבר לא מול אותה שורה בעורך."""
    tall = "```mermaid\nflowchart TB\n" + "".join(f"    N{i}[צעד {i}] --> N{i + 1}[צעד {i + 1}]\n" for i in range(9)) + "```\n"
    filler = "".join(f"## פרק {i}\n\n" + "טקסט של הפרק. " * 60 + "\n\n" for i in range(12))
    page = visit(draft=filler + tall + "\n# אחרי התרשים\n\n" + "עוד טקסט. " * 400 + "\n\n" + filler)
    poll(page, EDITOR_UP, "העורך עלה")
    poll(page, READY, "התצוגה מוכנה")
    sync.install(page)
    line = page.evaluate("() => Number([...document.querySelectorAll('[data-preview-canvas] h1')][0].dataset.sourceLine)")
    before = page.evaluate("() => document.querySelector('.mermaid-diagram').getBoundingClientRect().height")
    sync.lead(page, ".cm-scroller")
    sync.place_editor(page, line)
    poll(page, f"() => ({DRAWN})() === 1", "התרשים צויר")
    sync.settle(page, 500)
    after = page.evaluate("() => document.querySelector('.mermaid-diagram').getBoundingClientRect().height")
    assert after > before + 200, (before, after)
    state = sync.state(page, line)
    assert abs(state["editorDelta"]) <= SYNC_TOLERANCE_PX and abs(state["previewDelta"]) <= SYNC_TOLERANCE_PX, state


def test_the_two_sides_agree_after_mermaid_did_not_load(running, visit):
    """גם ההודעה שבמקום התרשים משנה את הגובה: היא נמוכה מהמקום ששמרנו לו. הבקשה מוחזקת עד שהגלילה נגמרה,
    כי גלילה שבאה אחרי הכשל מיישרת את הצדדים בעצמה."""
    running.site.refuse.add(MERMAID)
    running.site.hold[MERMAID] = threading.Event()
    filler = "".join(f"## פרק {i}\n\n" + "טקסט של הפרק. " * 60 + "\n\n" for i in range(12))
    page = visit(draft=filler + DIAGRAM + "\n# אחרי התרשים\n\n" + "עוד טקסט. " * 400 + "\n\n" + filler)
    poll(page, EDITOR_UP, "העורך עלה")
    poll(page, READY, "התצוגה מוכנה")
    sync.install(page)
    line = page.evaluate("() => Number([...document.querySelectorAll('[data-preview-canvas] h1')][0].dataset.sourceLine)")
    before = page.evaluate("() => document.querySelector('.mermaid-diagram').getBoundingClientRect().height")
    sync.lead(page, ".cm-scroller")
    sync.place_editor(page, line)
    running.site.hold[MERMAID].set()
    poll(page, "() => !!document.querySelector('.mermaid-diagram .alert-warning')", "ההודעה במקום התרשים")
    sync.settle(page, 500)
    assert page.evaluate("() => document.querySelector('.mermaid-diagram').getBoundingClientRect().height") < before - 100
    state = sync.state(page, line)
    assert abs(state["editorDelta"]) <= SYNC_TOLERANCE_PX and abs(state["previewDelta"]) <= SYNC_TOLERANCE_PX, state


def test_typing_keeps_the_room_of_diagrams_that_were_already_drawn(visit):
    """הגובה של תרשים שצויר נזכר, ולכן הקלדה רחוק ממנו לא מכווצת את המסמך ולא מזיזה את מה שמתחתיו."""
    tall = "```mermaid\nflowchart TB\n" + "".join(f"    N{i} --> N{i + 1}\n" for i in range(9)) + "```\n"
    page = visit(draft="# ראש\n\n" + "טקסט. " * 1500 + "\n\n" + tall + "\nסוף\n")
    poll(page, EDITOR_UP, "העורך עלה")
    poll(page, READY, "התצוגה מוכנה")
    _scroll_preview_to_the_end(page)
    poll(page, f"() => ({DRAWN})() === 1", "התרשים צויר")
    page.wait_for_timeout(300)
    height = "() => document.querySelector('.mermaid-diagram').getBoundingClientRect().height"
    drawn = page.evaluate(height)
    page.evaluate("() => { document.querySelector('[data-preview-canvas]').scrollTop = 0; }")
    page.evaluate(
        "() => { const v = window.editorManager.cmInstance; v.dispatch({changes: {from: 0, insert: 'פתיח חדש\\n\\n'}}); }"
    )
    poll(page, "() => document.querySelector('[data-preview-canvas]').textContent.includes('פתיח חדש')", "ההקלדה הגיעה לתצוגה")
    poll(page, READY, "התצוגה מוכנה")
    assert page.evaluate(f"() => ({DRAWN})()") == 0, "התנאי של הבדיקה: התרשים רחוק מהחלון, ועוד לא צויר שוב"
    assert abs(page.evaluate(height) - drawn) <= 1


def test_when_mermaid_does_not_load_the_place_says_so_and_the_next_edit_tries_again(running, visit):
    running.site.refuse.add(MERMAID)
    page = visit(draft="# כותרת\n\n" + DIAGRAM)
    poll(page, EDITOR_UP, "העורך עלה")
    poll(page, "() => !!document.querySelector('[data-preview-canvas] .mermaid-diagram .alert-warning')", "ההודעה במקום התרשים")
    assert page.evaluate(STATUS) == "ready"

    running.site.refuse.clear()
    _type_at_end(page, "\nעוד\n")
    poll(page, f"() => ({DRAWN})() === 1", "התרשים צויר בניסיון הבא")


# --- מתי לא טוענים, ומה קורה בזמן ההמתנה ------------------------------------------------------------------------------


def test_a_document_without_a_diagram_never_asks_for_mermaid(running, visit):
    editor = visit(draft="# כותרת\n\n| א | ב |\n|---|---|\n| 1 | 2 |\n\n$x^2$\n")
    poll(editor, EDITOR_UP, "העורך עלה")
    poll(editor, READY, "התצוגה מוכנה")
    document = visit(DOCUMENT)
    poll(document, "() => !!document.querySelector('#md-content h1')", "תצוגת המסמך")
    document.wait_for_timeout(500)
    assert running.site.count(ENGINE) == 2 and running.site.count(MERMAID) == 0, running.site.requests


def test_the_document_view_loads_mermaid_when_there_is_a_diagram(running, visit, monkeypatch):
    monkeypatch.setattr(
        running.site, "document", _document_page(running.wa, "# כותרת\n\n" + DIAGRAM + "\n```js\nlet a = 1;\n```\n").encode()
    )
    page = visit(DOCUMENT)
    poll(page, "() => !!document.querySelector('#md-content svg[aria-roledescription^=\"flowchart\"]')", "התרשים צויר")
    assert running.site.count(MERMAID) == 1
    poll(page, "() => document.querySelectorAll('#md-content .code-block').length === 1", "רק בלוק הקוד קיבל מסגרת")


def test_typing_while_the_engine_loads_renders_once_with_the_latest_text(running, visit):
    running.site.hold[ENGINE] = threading.Event()
    page = visit(draft="# ראשון\n")
    poll(page, EDITOR_UP, "העורך עלה בלי לחכות למנוע")
    page.evaluate(
        """() => { window.__sources = []; const r = window.MarkdownLiveRenderer, original = r.renderWithAnchors;
          r.renderWithAnchors = (text, ...rest) => { window.__sources.push(text); return original(text, ...rest); }; }"""
    )
    for word in ("שני", "שלישי"):
        before = _fetch_turn(page)
        _type_at_end(page, f"\n{word}\n")
        poll(page, f"() => window.livePreviewController.state.fetchTurn > {before}", "ההקלדה הגיעה לתצוגה, שמחכה למנוע")
    assert page.evaluate("() => window.__sources") == []
    running.site.hold[ENGINE].set()
    poll(page, READY, "התצוגה מוכנה")
    page.wait_for_timeout(300)
    sources = page.evaluate("() => window.__sources")
    assert len(sources) == 1 and sources[0].rstrip().endswith("שלישי"), sources
    assert running.site.count(ENGINE) == 1


@pytest.mark.parametrize("path", ["/markdown-editor", "/about"])
def test_the_font_and_the_icons_come_from_the_site(running, visit, path):
    """אתרים אחרים לא נפתרים כאן, ובכל זאת הטקסט ב-Heebo והאייקונים מצוירים: ``tests/test_site_fonts.py``."""
    page = visit(path)
    poll(page, "() => document.fonts.status === 'loaded' && [...document.fonts].some((f) => f.family.includes('Heebo')"
               " && f.status === 'loaded')", "Heebo נטען")
    asked = page.evaluate("() => [...document.querySelectorAll('link[rel=stylesheet], link[rel=preconnect]')].map((l) => l.href)")
    assert not [url for url in asked if "googleapis" in url or "gstatic" in url or "cdnjs" in url], asked
    if path == "/about":
        return
    icons = page.evaluate(
        """() => ({missing: document.body.classList.contains('no-fa-icons'),
                   solid: [...document.fonts].some((f) => f.family.includes('Font Awesome 6 Free') && f.status === 'loaded')})"""
    )
    assert icons == {"missing": False, "solid": True}
    poll(page, READY, "התצוגה מוכנה")
    buttons = page.evaluate(
        "() => [...document.querySelectorAll('button')].map((b) => [b.className, getComputedStyle(b).fontFamily.replaceAll('\"', '')])"
    )
    assert any("md-copy-btn" in name for name, _font in buttons), "התנאי של הבדיקה: יש כפתור בתוך בלוק קוד"
    assert [b for b in buttons if not b[1].startswith("Heebo")] == []


def test_a_second_visit_does_not_download_codemirror_again(running, visit):
    page = visit()
    poll(page, EDITOR_UP, "העורך עלה")
    assert running.site.count(CODEMIRROR) == 1
    second = page.context.new_page()
    second.goto(running.base + "/markdown-editor")
    poll(second, EDITOR_UP, "העורך עלה בביקור השני")
    assert running.site.count(CODEMIRROR) == 1, "החבילה של העורך ירדה מחדש"
