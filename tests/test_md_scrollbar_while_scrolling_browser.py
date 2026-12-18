"""פס הגלילה של בלוק קוד ושל טבלה רחבה במסמך Markdown — רק בזמן גלילה, בתצוגת המסמך ובתצוגה החיה.

**מה השתנה.** עד דצמבר 2026 הפס הדק של בלוק קוד או של טבלה רחבה היה גלוי כל הזמן. היום הוא מופיע עם תחילת הגלילה
ונעלם ברגע שהיא נגמרת: ``webapp/static/js/md-scrollbars.js`` מסמן את האלמנט שגולל, ו-``md-content-layout.css`` מסתיר
את הפס של מי שאינו מסומן. ההסבר המלא בראש ``md-scrollbars.js``.

**איך נמדד "גלוי".** לפי הפיקסלים של שורת הפס עצמה, בצילום של הדפדפן — לא לפי מחלקה או תכונה: אלה אומרות מה הקוד
ביקש, והפיקסלים אומרים מה המשתמש רואה. כשהפס מוסתר השורה היא הרקע בלבד, בצבע אחד; כשהוא גלוי יש בה גם ידית וגם מסילה.
בערכה כהה, שבה הידית והמסילה רחוקות זו מזו (``dark-mode.css``), ובבלוקי הקוד גם בערכת ברירת המחדל, שבה הן קרובות מאוד
(``base.html``) אבל עדיין שני צבעים שונים בצילום (``CASES``). ``--hide-scrollbars``, שהדפדפן הנשלט מפעיל כברירת
מחדל, מוסר בהרמה — בלעדיו אין פס לצלם (כמו ב-``tests/test_sticky_note_search_browser.py``).

**איך גוללים.** באצבע, דרך ``Input.dispatchTouchEvent`` (``Touch`` ב-``tests/_browser_harness.py``), ולא
ב-``scrollLeft``: גלילה מתוך הקוד אינה מבדילה בין אצבע שעדיין על המסך לאצבע שעזבה, וזה בדיוק מה שנבדק.

**מה נבדק.** בתצוגת המסמך: בלוק קוד, טבלה רחבה, וקטע קוד פנימי בבלוק עברי (שגולל בעצמו) — הפס מוסתר במנוחה, גלוי
כשהאצבע גוללת ועדיין על המסך, ומוסתר שוב אחרי ``scrollend``, כשהשורה זהה לזו שלפני הגלילה. בערכת ניגודיות גבוהה הפס
גלוי גם במנוחה (החלטת המשתמש). בדפדפן בלי ``scrollend`` הפס נעלם אחרי ``FALLBACK_QUIET_MS`` בלי אירוע גלילה, גם כשהאצבע
עוד על המסך. בתצוגה החיה (העורך הציבורי, ``/markdown-editor``, שמריץ את ``LivePreviewController`` האמיתי): אותו
דבר בבלוק קוד ובטבלה, הגלילה לאורך של התצוגה עצמה אינה מסומנת, ו-HTML של הייצוא (``renderForExport``) יוצא בלי התוויות.

**איך העמודים מוגשים.** תצוגת המסמך — ``render_template`` עם נתוני דוגמה, בלי מסד, כמו ב-
``tests/test_md_reading_column_browser.py``. העורך הציבורי — מהראוט האמיתי, כמו ב-
``tests/test_markdown_editor_browser.py``. הסטטיקה מ-``test_client`` של Flask, ובקשה לאתר חיצוני נחסמת.
מדולג כשאין Chromium.
"""

from __future__ import annotations

import io
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

from _browser_harness import Touch, poll  # noqa: E402

HOST = "ck.test"
ORIGIN = f"https://{HOST}"
TABLET = {"width": 1280, "height": 800}

#: בלוק קוד רחב, טבלה רחבה, ובלוק עברי עם קטע קוד פנימי ארוך (``wrapInnerFences`` עוטף אותו, והעטיפה גוללת בעצמה).
#: הבלוק העברי בצורה של ``LONG_INNER`` ב-``tests/test_rtl_inner_fences_browser.py``: חלק העברית באותיות מעל
#: ``HEBREW_THRESHOLD`` (``utils/rtl-code.js``), אחרת הבלוק אינו ``rtl-code`` ואין בו קטע פנימי.
MARKDOWN = (
    "# פסי גלילה\n\n"
    "## קוד\n\n"
    "```python\ndef f(" + ", ".join(f"argument_{i}" for i in range(30)) + "):\n    return None\n```\n\n"
    "## טבלה\n\n"
    "| " + " | ".join(f"עמודה-רחבה-מספר-{i}" for i in range(16)) + " |\n|" + "---|" * 16 + "\n"
    "| " + " | ".join(str(i) for i in range(16)) + " |\n\n"
    "## עברית\n\n"
    "````markdown\n"
    + "".join(f"שורה עברית מספר {i} בדוגמה שלפני הקוד\n" for i in range(6))
    + "```python\nvalue = compute(" + ", ".join(f"p_{i}" for i in range(24)) + ")\n```\n"
    "שורה עברית אחרונה בדוגמה\n````\n"
)

#: מה גולל בכל מקרה: ה-``code`` שבתוך ה-``pre`` (``.hljs`` גולל, ולא ה-``pre``), הטבלה, והקטע הפנימי.
SCROLLERS = {
    "code": "#md-content .code-block pre:not(.rtl-code) > code",
    "table": "#md-content table",
    "inner-fence": "#md-content pre.rtl-code .rtl-code-ltr",
}

#: האלמנט קיים, רחב מהעמודה, ושום אנימציה סופית אינה רצה — הכותרות והבלוקים של תצוגת המסמך נכנסים באנימציה, וצילום
#: באמצעה היה מצלם שורה שזזה. אנימציה אינסופית (בעורך הציבורי יש אחת) לעולם אינה נגמרת, ולכן אינה נספרת.
READY_JS = """(sel) => {
  const el = document.querySelector(sel);
  if (!el) return 'missing: ' + sel;
  if (el.scrollWidth <= el.clientWidth) return 'does not overflow: ' + sel;
  const moving = document.getAnimations().filter((a) => a.playState === 'running'
    && a.effect && a.effect.getComputedTiming().endTime !== Infinity).length;
  return moving === 0 || 'animations: ' + moving;
}"""

#: שורת הפס האופקי של האלמנט: מתחת לאזור התוכן, בתוך המסגרת. הגובה הוא ההפרש בין הגובה החיצוני לפנימי.
BAR_ROW_JS = """(sel) => {
  const el = document.querySelector(sel);
  const s = getComputedStyle(el), r = el.getBoundingClientRect();
  const bt = parseFloat(s.borderTopWidth), bb = parseFloat(s.borderBottomWidth), bl = parseFloat(s.borderLeftWidth);
  const bar = el.offsetHeight - el.clientHeight - bt - bb;
  return {x: Math.round(r.left + bl), y: Math.round(r.bottom - bb - bar),
          width: el.clientWidth, height: Math.round(bar)};
}"""

STATE_JS = """(sel) => {
  const el = document.querySelector(sel);
  return {scrolling: el.hasAttribute('data-md-scrolling'), left: el.scrollLeft, dir: getComputedStyle(el).direction};
}"""

CENTRE_JS = """(sel) => {
  const r = document.querySelector(sel).getBoundingClientRect();
  return {x: r.left + r.width / 2, y: r.top + r.height / 2};
}"""


def _colours(png: bytes) -> set:
    from PIL import Image  # מוצמד ב-requirements/base.txt

    return set(Image.open(io.BytesIO(png)).convert("RGB").getdata())


def _bar(page, sel: str) -> bytes:
    clip = page.evaluate(BAR_ROW_JS, sel)
    assert clip["height"] >= 1, f"אין פס גלילה אופקי ב-{sel}: {clip}"
    return page.screenshot(clip=clip)


def _scroll_and_hold(page, cdp, sel: str) -> Touch:
    """אצבע על האלמנט, גלילה לרוחב, והאצבע נשארת על המסך. מחזיר את ה-``Touch`` כדי שהבדיקה תרים אותה."""
    page.evaluate("(sel) => document.querySelector(sel).scrollIntoView({block: 'center'})", sel)
    page.wait_for_timeout(300)
    start = page.evaluate(STATE_JS, sel)
    c = page.evaluate(CENTRE_JS, sel)
    # תוכן משמאל לימין נגלל באצבע שזזה שמאלה, ותוכן מימין לשמאל — ימינה.
    step = -40 if start["dir"] == "ltr" else 40
    touch = Touch(cdp)
    touch.start(c["x"], c["y"])
    for i in range(1, 9):
        touch.move(c["x"] + step * i, c["y"])
        page.wait_for_timeout(16)
    moved = page.evaluate(STATE_JS, sel)
    assert moved["left"] != start["left"], f"האצבע לא גללה את {sel}: {start} -> {moved}"
    return touch


def _launch(pw, executable):
    kwargs = {"ignore_default_args": ["--hide-scrollbars"]}
    if executable:
        kwargs["executable_path"] = executable
    try:
        return pw.chromium.launch(**kwargs)
    except Exception as exc:  # כשל חולף בהרמה, אחרי שהשער כבר אמר שיש דפדפן
        pytest.skip(f"Chromium לא עלה: {exc}")


def _no_db(*args, **kwargs):
    raise RuntimeError("no database in this test")


def _render_document(wa) -> str:
    from flask import render_template, session

    user = {"id": 1, "first_name": "x", "username": "x"}
    with wa.app.test_request_context("/md/1"):
        session["user_id"] = 1
        session["user_data"] = user
        return render_template(
            "md_preview.html",
            user=user,
            file={"id": "1", "file_name": "doc.md", "language": "markdown"},
            md_code=MARKDOWN,
            bot_username="x",
            can_save_shared=False,
            is_admin=False,
        )


def _route(client, pages: dict):
    def handle(route):
        u = urlsplit(route.request.url)
        if u.hostname != HOST:
            return route.abort()
        if u.path in pages:
            return route.fulfill(status=200, body=pages[u.path], content_type="text/html; charset=utf-8")
        r = client.get(u.path + (f"?{u.query}" if u.query else ""))
        route.fulfill(
            status=r.status_code,
            body=r.data,
            headers={k: v for k, v in r.headers.items() if k.lower() == "content-type"},
        )

    return handle


#: בדפדפן בלי ``scrollend``: ``'onscrollend' in element`` שקרי. נרשם לפני הסקריפטים של העמוד.
WITHOUT_SCROLLEND = (
    "delete HTMLElement.prototype.onscrollend;"
    " delete Document.prototype.onscrollend;"
    " delete Window.prototype.onscrollend;"
)


@pytest.fixture(scope="module")
def browser(chromium_executable):
    """דפדפן אחד לכל הקובץ: ``sync_playwright`` שני בזמן שהראשון חי נכשל ("Sync API inside the asyncio loop")."""
    with sync_playwright() as pw:
        b = _launch(pw, chromium_executable)
        try:
            yield b
        finally:
            b.close()


@pytest.fixture(scope="module")
def document_server():
    """תצוגת המסמך מרונדרת פעם אחת, בלי מסד, ו-``test_client`` לסטטיקה."""
    import webapp.app as wa

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(wa, "get_db", _no_db)
        yield {"/doc": _render_document(wa)}, wa.app.test_client()


@pytest.fixture
def doc(browser, document_server):
    """``doc(theme='dark', init_script=None)`` — דף של תצוגת המסמך, ו-CDP לאצבע. כל הקשר נסגר בסוף הבדיקה."""
    pages, client = document_server
    contexts = []

    def open_page(theme: str = "dark", init_script: str | None = None):
        ctx = browser.new_context(viewport=TABLET, device_scale_factor=1, has_touch=True, is_mobile=True)
        contexts.append(ctx)
        if init_script:
            ctx.add_init_script(init_script)
        ctx.route("**/*", _route(client, pages))
        page = ctx.new_page()
        page.goto(f"{ORIGIN}/doc")
        page.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", theme)
        for sel in SCROLLERS.values():
            poll(page, READY_JS, f"{sel} מרונדר ורחב מהעמודה", sel)
        return page, ctx.new_cdp_session(page)

    try:
        yield open_page
    finally:
        for ctx in contexts:
            ctx.close()


#: כל סוג בערכה הכהה, ובלוקי הקוד גם בערכת ברירת המחדל. **טבלה ב-Classic אינה נבדקת, כי הפס שלה אינו נראה שם גם בלי
#: השינוי:** הידית והמסילה של ``base.html`` הן לבן שקוף, והטבלה יושבת על הנייר הלבן — השורה יצאה לבן אחד גם באמצע
#: הגלילה (נמדד בכרומיום 158, דצמבר 2026). בלוק קוד יושב על רקע אפור-בהיר, ושם שני הצבעים נבדלים.
CASES = [(kind, "dark") for kind in SCROLLERS] + [("code", "classic"), ("inner-fence", "classic")]


@pytest.mark.parametrize(("kind", "theme"), CASES)
def test_in_the_document_the_bar_shows_only_while_a_finger_scrolls(doc, kind, theme):
    sel = SCROLLERS[kind]
    page, cdp = doc(theme=theme)
    poll(page, "() => document.getElementById('md-content').dataset.mdScrollbars === 'while-scrolling' || 'not wired'",
         "המאזינים של md-scrollbars.js רשומים על #md-content")
    page.evaluate("(sel) => document.querySelector(sel).scrollIntoView({block: 'center'})", sel)
    page.wait_for_timeout(300)

    rest = _bar(page, sel)
    assert len(_colours(rest)) == 1, f"{kind}: הפס גלוי לפני שגוללים — {_colours(rest)}"

    touch = _scroll_and_hold(page, cdp, sel)
    page.wait_for_timeout(400)   # האצבע עומדת על המסך: הגלילה עוד לא נגמרה
    held_state = page.evaluate(STATE_JS, sel)
    held = _bar(page, sel)
    touch.end()
    assert held_state["scrolling"], f"{kind}: האלמנט לא סומן כגולל בזמן שהאצבע עליו — {held_state}"
    assert len(_colours(held)) >= 2, f"{kind}: הפס לא נראה בזמן הגלילה — {_colours(held)}"

    poll(page, "(sel) => !document.querySelector(sel).hasAttribute('data-md-scrolling')",
         f"{kind}: התווית יורדת אחרי שהאצבע עזבה", sel)
    after = _bar(page, sel)
    assert after == rest, f"{kind}: אחרי הגלילה השורה של הפס אינה כמו לפניה — {_colours(after)} מול {_colours(rest)}"


def test_in_high_contrast_the_bar_stays_visible(doc):
    sel = SCROLLERS["code"]
    page, _cdp = doc(theme="high-contrast")
    page.evaluate("(sel) => document.querySelector(sel).scrollIntoView({block: 'center'})", sel)
    page.wait_for_timeout(300)
    assert page.evaluate("document.getElementById('md-content').dataset.mdScrollbars") == "while-scrolling"
    rest = _colours(_bar(page, sel))
    # ``high-contrast.css``: מסילה שחורה וידית אפורה, שתיהן ``!important``.
    assert {(0, 0, 0), (136, 136, 136)} <= rest, f"בניגודיות גבוהה הפס לא גלוי במנוחה — {rest}"


def test_without_scrollend_the_bar_hides_after_a_quiet_pause(doc):
    sel = SCROLLERS["code"]
    page, cdp = doc(init_script=WITHOUT_SCROLLEND)
    knows = page.evaluate("'onscrollend' in document.getElementById('md-content')")
    assert knows is False, "תנאי מקדים: הדפדפן עדיין מכיר scrollend"
    quiet_ms = page.evaluate("window.MdScrollbars.FALLBACK_QUIET_MS")

    touch = _scroll_and_hold(page, cdp, sel)
    assert page.evaluate(STATE_JS, sel)["scrolling"], "האלמנט לא סומן כגולל בזמן הגלילה"
    # האצבע עדיין על המסך ואינה זזה. עם ``scrollend`` התווית הייתה נשארת עד שהאצבע עוזבת; בלעדיו — שקט של
    # ``FALLBACK_QUIET_MS`` הוא סוף הגלילה.
    page.wait_for_timeout(quiet_ms + 300)
    held = page.evaluate(STATE_JS, sel)
    touch.end()
    assert not held["scrolling"], f"בלי scrollend התווית לא ירדה אחרי {quiet_ms}ms של שקט — {held}"


# ── התצוגה החיה ────────────────────────────────────────────────────────────────────────────────────────────────────

EDITOR_URL = f"http://{HOST}/markdown-editor"
LIVE_SCROLLERS = {
    "code": "[data-preview-canvas] .code-block pre:not(.rtl-code) > code",
    "table": "[data-preview-canvas] table",
}
FAKE_THEME = {
    "id": "everforest_dark",
    "name": "Everforest Dark",
    "description": "",
    "colors": {"--bg-primary": "#2d353b"},
    "syntax_css": "",
    "syntax_colors": {},
    "is_featured": False,
}


@pytest.fixture(scope="module")
def live(browser):
    """העורך הציבורי עם המסמך בתצוגה החיה: ``(page, cdp)``."""
    import webapp.app as wa

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            wa,
            "_get_shared_theme_cached",
            lambda theme_id: dict(FAKE_THEME) if theme_id == "everforest_dark" else None,
        )
        client = wa.app.test_client()
        ctx = browser.new_context(viewport=TABLET, device_scale_factor=1, has_touch=True, is_mobile=True)
        try:
            ctx.route("**/*", _route(client, {}))
            page = ctx.new_page()
            page.goto(EDITOR_URL)
            poll(page, "() => !!(window.editorManager && window.editorManager.cmInstance) || 'no editor'", "העורך עלה")
            page.evaluate(
                "(t) => { const v = window.editorManager.cmInstance;"
                " v.dispatch({changes: {from: 0, to: v.state.doc.length, insert: t}}); }",
                MARKDOWN,
            )
            page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
            for sel in LIVE_SCROLLERS.values():
                poll(page, READY_JS, f"{sel} מרונדר בתצוגה החיה ורחב ממנה", sel)
            yield page, ctx.new_cdp_session(page)
        finally:
            ctx.close()


@pytest.mark.parametrize("kind", list(LIVE_SCROLLERS))
def test_in_the_live_preview_the_bar_shows_only_while_a_finger_scrolls(live, kind):
    page, cdp = live
    sel = LIVE_SCROLLERS[kind]
    canvas = page.evaluate(
        "() => { const c = document.querySelector('[data-preview-canvas]');"
        " return {id: c.id, wired: c.dataset.mdScrollbars}; }"
    )
    assert canvas == {"id": "md-content", "wired": "while-scrolling"}, f"ה-canvas של התצוגה החיה: {canvas}"
    page.evaluate("(sel) => document.querySelector(sel).scrollIntoView({block: 'center'})", sel)
    page.wait_for_timeout(300)

    rest = _bar(page, sel)
    assert len(_colours(rest)) == 1, f"{kind}: הפס גלוי לפני שגוללים — {_colours(rest)}"
    touch = _scroll_and_hold(page, cdp, sel)
    page.wait_for_timeout(400)
    held = _bar(page, sel)
    touch.end()
    assert len(_colours(held)) >= 2, f"{kind}: הפס לא נראה בזמן הגלילה — {_colours(held)}"
    poll(page, "(sel) => !document.querySelector(sel).hasAttribute('data-md-scrolling')",
         f"{kind}: התווית יורדת אחרי שהאצבע עזבה", sel)
    assert _bar(page, sel) == rest, f"{kind}: אחרי הגלילה השורה של הפס אינה כמו לפניה"


def test_the_live_preview_pane_scrolling_down_is_not_marked(live):
    page, _cdp = live
    marked = page.evaluate(
        """async () => {
          const c = document.querySelector('[data-preview-canvas]');
          if (c.scrollHeight <= c.clientHeight) return 'the pane does not scroll';
          let seen = false;
          const watch = () => { if (c.hasAttribute('data-md-scrolling')) seen = true; };
          c.addEventListener('scroll', watch);
          c.scrollTop = c.scrollHeight;
          await new Promise((r) => setTimeout(r, 300));
          c.removeEventListener('scroll', watch);
          return seen || c.hasAttribute('data-md-scrolling');
        }"""
    )
    if marked == "the pane does not scroll":
        pytest.fail("תנאי מקדים: התצוגה החיה אינה גוללת לאורך, ואין מה לבדוק")
    assert marked is False, "הגלילה לאורך של התצוגה החיה עצמה סומנה כגלילה של בלוק"


def test_the_exported_html_carries_no_scrollbar_labels(live):
    page, _cdp = live
    html = page.evaluate(
        """async (text) => {
          const box = await window.MarkdownLiveRenderer.renderForExport(text, {});
          return box.outerHTML;
        }""",
        MARKDOWN,
    )
    assert "code-block" in html, "תנאי מקדים: הייצוא בנה בלוק קוד"
    assert "data-md-scroll" not in html, "ה-HTML של הייצוא נושא תווית של md-scrollbars.js — שם אין מי שיחזיר את הפס"
