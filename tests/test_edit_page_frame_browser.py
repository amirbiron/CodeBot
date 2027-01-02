"""עמוד העריכה בדפדפן אמיתי: הכיוון של העורך לפי השפה, נגיעה במסגרת שלו, וההודעה הזמנית בשורת הכפתורים.

התיקונים יושבים בקבצים המשותפים לכל עמודי העורך (``split-view.css``, ``editor-manager.js`` ו-
``codemirror-custom.css``), ונמדדו קודם בעורך הציבורי (``tests/test_markdown_editor_browser.py``). כאן הם
נבדקים בעמוד העריכה, כי שם הם נראים במלואם:

- **הכיוון.** קובץ Markdown — העורך מימין לשמאל, עם מספרי השורות מימין; קובץ קוד — משמאל לימין. הכיוון מתחלף עם
  השפה בזמן העבודה, ולכן ההחלפה נבדקת כאן ולא בעורך הציבורי, שבו השפה קבועה. עד 27.12.2026 כל קובץ היה משמאל לימין.
- **השטח שסביב העורך.** נגיעה ליד העורך — הריפוד של הפאנל, הגבול של ה-Split View, או השטח הריק שמחוץ לו — הכניסה את
  הסמן לטקסט, ובנייד פתחה מקלדת. יש לזה שני מנגנונים, וכל אחד נחסם במקום אחר: Chrome מציב את הסמן בטקסט הקרוב לנגיעה
  (``split-view.css``), ומחשיב אצבע רחבה ליד העורך כנגיעה בו (``guardAgainstTouchesOutside`` ב-``editor-manager.js``).
  אותה בדיקה רצה גם על העורך הציבורי, ב-``tests/test_markdown_editor_browser.py``.
- **ההודעה הזמנית** ("כל הקוד סומן"). היא מופיעה במקום התווית שבשורת הכפתורים, ולכן העורך לא זז.

העמוד מרונדר מ-``edit_file.html`` עם ``render_template`` ונתוני דוגמה, בלי מסד: ``get_db`` זורק, ו-
``inject_globals`` ממשיך בלי מסמך משתמש, כמו בכל כשל מסד. מדולג כשאין Chromium.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
from urllib.parse import quote, urlsplit

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

import _scroll_sync_harness as sync  # noqa: E402
from _browser_harness import SHOWN_ROWS_JS, assert_the_dead_area_is_sealed, finger_tap, poll, shown_rtl  # noqa: E402

HOST = "ck.test"
ORIGIN = f"https://{HOST}"
CODE = "# כותרת\n\n" + "\n\n".join(
    f"line {i} with some text that runs to the right edge" for i in range(40)
)


#: העמודים של הבדיקות: קובץ Markdown, קובץ קוד, ועמוד ההעלאה הריק.
LANGUAGES = ["text", "python", "markdown"]


def _render_edit_page(wa, file_name="notes.md", language="markdown") -> str:
    from flask import render_template, session

    user = {"id": 1, "first_name": "x", "username": "x"}
    file = {
        "id": "1",
        "file_name": file_name,
        "language": language,
        "description": "",
        "tags": [],
        "is_large": False,
        "source_url": "",
    }
    with wa.app.test_request_context("/edit/1"):
        session["user_id"] = 1
        session["user_data"] = user
        return render_template(
            "edit_file.html",
            user=user,
            file=file,
            code_value=CODE,
            languages=LANGUAGES,
            existing_images=[],
            error=None,
            success=None,
        )


def _render_upload_page(wa) -> str:
    from flask import render_template, session

    user = {"id": 1, "first_name": "x", "username": "x"}
    with wa.app.test_request_context("/upload"):
        session["user_id"] = 1
        session["user_data"] = user
        return render_template(
            "upload.html", user=user, languages=LANGUAGES, bot_username="x", error=None, success=None
        )


@pytest.fixture(scope="module")
def edit_page(chromium_executable):
    import webapp.app as wa

    def _no_db(*args, **kwargs):
        raise RuntimeError("no database in this test")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(wa, "get_db", _no_db)
        pages = {
            "/edit": _render_edit_page(wa),
            "/edit-code": _render_edit_page(wa, "notes.py", "python"),
            "/upload-page": _render_upload_page(wa),
        }
        client = wa.app.test_client()
        with sync_playwright() as pw:
            try:
                browser = (
                    pw.chromium.launch(executable_path=chromium_executable)
                    if chromium_executable
                    else pw.chromium.launch()
                )
            except Exception as exc:  # כשל חולף בהרמה, אחרי שהשער כבר אמר שיש דפדפן
                pytest.skip(f"Chromium לא עלה: {exc}")
            ctx = browser.new_context(
                viewport={"width": 1000, "height": 620},
                device_scale_factor=2,
                is_mobile=True,
                has_touch=True,
            )
            # https: הלוח (``navigator.clipboard``) זמין רק בהקשר מאובטח, וכפתור "הדבק" קורא ממנו
            ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=ORIGIN)

            def handle(route):
                u = urlsplit(route.request.url)
                if u.hostname != HOST:
                    return route.abort()
                if u.path in pages:
                    return route.fulfill(
                        status=200, body=pages[u.path], content_type="text/html; charset=utf-8"
                    )
                r = client.get(u.path + (f"?{u.query}" if u.query else ""))
                route.fulfill(
                    status=r.status_code,
                    body=r.data,
                    headers={k: v for k, v in r.headers.items() if k.lower() == "content-type"},
                )

            ctx.route("**/*", handle)
            page = ctx.new_page()
            page.goto(f"{ORIGIN}/edit")
            page.wait_for_selector(".cm-editor", timeout=30000)
            try:
                yield page
            finally:
                browser.close()


@contextlib.contextmanager
def _opened(edit_page, path, size=None, init=None):
    """דף נפרד באותו הקשר, שנסגר בסוף הבדיקה: כל עוד הוא פתוח ``edit_page`` ברקע, ו-Chromium לא מקדם שם מעברי CSS
    וגלילה. ``size`` — (רוחב, גובה) של החלון; ``init`` — סקריפט שרץ לפני הסקריפטים של העמוד."""
    page = edit_page.context.new_page()
    try:
        if size:
            page.set_viewport_size({"width": size[0], "height": size[1]})
        if init:
            page.add_init_script(init)
        page.goto(f"{ORIGIN}{path}")
        page.wait_for_selector(".cm-editor", timeout=30000)
        yield page
    finally:
        page.close()


def test_tapping_the_frame_beside_the_editor_does_not_put_the_caret_in_it(edit_page):
    page = edit_page
    page.click('[data-action="toggle-live-preview"]')
    page.wait_for_function(
        "document.querySelector('[data-preview-status]').dataset.state === 'ready'", timeout=30000
    )
    _tap_the_frame(page, "rtl")


def test_tapping_the_frame_of_a_code_file_does_not_put_the_caret_in_it(edit_page):
    """אותו דבר בקובץ קוד, שבו הטקסט נמשך עד הצד הימני של העורך. אין לו תצוגה חיה."""
    with _opened(edit_page, "/edit-code") as page:
        _tap_the_frame(page, "ltr")


def _tap_the_frame(page, direction):
    page.evaluate(
        "() => document.getElementById('livePreviewRoot').scrollIntoView({block: 'start'})"
    )
    geo = page.evaluate(
        """() => {
      const q = (sel) => document.querySelector(sel).getBoundingClientRect();
      return {root: q('#livePreviewRoot'), panel: q('.split-panel--editor'), cm: q('.codemirror-container')};
    }"""
    )
    y = int(min(geo["cm"]["y"] + 60, 600))
    assert (
        page.evaluate("() => getComputedStyle(document.querySelector('.cm-content')).direction")
        == direction
    )

    # משני הצדדים: הטקסט נוגע בצד ימין בעורך משמאל לימין, ובצד שמאל בעורך מימין לשמאל
    points = {
        "split-view border": int(geo["root"]["x"] + geo["root"]["width"] - 1),
        "editor panel padding, right": int(geo["panel"]["x"] + geo["panel"]["width"] - 4),
        "editor panel padding, left": int(geo["panel"]["x"] + 4),
    }
    for name, x in points.items():
        page.evaluate("() => document.activeElement && document.activeElement.blur()")
        page.touchscreen.tap(x, y)
        page.wait_for_timeout(250)
        editable = page.evaluate(
            "() => { const a = document.activeElement;"
            " return !!a && (a.isContentEditable || a.tagName === 'TEXTAREA'); }"
        )
        assert not editable, f"נגיעה ב-{name} ({x}, {y}) הכניסה את הסמן לעורך"

    # בקרה: נגיעה בטקסט עצמו כן נכנסת לעורך — אחרת הבדיקה הייתה עוברת גם על עורך שאינו מגיב
    text_side = 120 if direction == "ltr" else geo["cm"]["width"] - 120
    page.touchscreen.tap(int(geo["cm"]["x"] + text_side), y)
    page.wait_for_timeout(250)
    assert page.evaluate("() => document.activeElement.isContentEditable")


#: מה פתוח בעמוד בזמן שנוגעים מסביב לעורך. לכל מצב יש קצה אחר שבו הטקסט קרוב לשטח המת.
SEALED_STATES = {
    "markdown": ("/edit", None),
    "markdown-preview": ("/edit", "preview"),
    "markdown-no-gutter": ("/edit", "no-gutter"),
    "markdown-simple": ("/edit", "simple"),
    "code": ("/edit-code", None),
    "code-simple": ("/edit-code", "simple"),
    "upload": ("/upload-page", None),
}


@pytest.mark.parametrize("radius", [1, 14])
@pytest.mark.parametrize("state", SEALED_STATES)
def test_a_touch_in_the_dead_area_around_the_editor_stays_out_of_it(edit_page, state, radius):
    """עד 27.12.2026 רק ה-Split View עצמו היה חסום: נגיעה בשטח הריק שלידו הציבה את הסמן בעורך (נמדד בכל המצבים שכאן),
    ואצבע רחבה נכנסה גם מהמסגרת. ברדיוס 1 נבדק "הטקסט הקרוב", וברדיוס 14 גם ההצמדה של Chromium."""
    path, mode = SEALED_STATES[state]
    with _opened(edit_page, path) as page:
        try:
            if mode == "preview":
                _set_preview(page, True)
            elif mode == "no-gutter":
                page.click(".btn-editor-gutter")
            elif mode == "simple":
                page.click(".btn-switch-editor")
                page.wait_for_function("window.editorManager.currentEditor === 'simple'", timeout=10000)
            assert_the_dead_area_is_sealed(page, radius)
        finally:
            _forget_editor_choice(page)
            _forget_gutter_choice(page)


def test_a_mouse_click_beside_a_touch_still_works(edit_page):
    """מחשב עם מסך מגע: אחרי נגיעה מחוץ לעורך, לחיצת עכבר בתוכו נכנסת אליו. הנקודה של הנגיעה לא נשארת בזיכרון."""
    with _opened(edit_page, "/edit") as page:
        page.evaluate("() => document.querySelector('.codemirror-container').scrollIntoView({block: 'center'})")
        box = page.evaluate("() => { const r = document.querySelector('.cm-content').getBoundingClientRect(); return [r.right - 60, document.querySelector('.codemirror-container').getBoundingClientRect().top + 60]; }")
        page.touchscreen.tap(3, box[1])
        page.wait_for_timeout(100)
        assert not page.evaluate("() => document.activeElement.isContentEditable")
        page.mouse.click(*box)
        assert page.evaluate("() => document.activeElement.isContentEditable")


def test_one_touch_record_serves_every_editor_on_the_page(edit_page):
    """איפה האצבע נגעה הוא עובדה אחת של העמוד, ולכן יש מאזין אחד על ``document`` גם כשיש יותר ממכל עורך אחד, והוא משרת
    את כולם. כל מכל נשמר פעם אחת, גם אם ``initEditor`` נקרא עליו שוב."""
    with _opened(edit_page, "/edit") as page:
        result = page.evaluate(
            """() => {
          const added = {page: 0, box: 0};
          const listen = document.addEventListener;
          document.addEventListener = function (type, ...rest) {
            if (type === 'pointerdown') added.page += 1;
            return listen.call(this, type, ...rest);
          };
          const boxes = [0, 1].map((i) => {
            const box = document.createElement('div');
            box.style.cssText = `position: fixed; z-index: 99999; top: ${200 + i * 100}px; left: 300px; width: 200px;`;
            box.innerHTML = '<textarea name="code" style="display: block; width: 200px; height: 40px;"></textarea>';
            document.body.append(box);
            const own = box.addEventListener;
            box.addEventListener = function (type, ...rest) { if (type === 'mousedown') added.box += 1; return own.call(this, type, ...rest); };
            window.editorManager.guardAgainstTouchesOutside(box);
            window.editorManager.guardAgainstTouchesOutside(box);
            return box;
          });
          document.addEventListener = listen;
          const at = (box) => { const r = box.firstChild.getBoundingClientRect(); return [r.left, r.top + r.height / 2]; };
          return {added, at: boxes.map(at)};
        }"""
        )
        assert result["added"] == {"page": 0, "box": 2}, "המאזין של העמוד כבר רשום מהעורך עצמו"
        cdp = page.context.new_cdp_session(page)
        for x, y in result["at"]:
            entered = []
            for dx in (-5, 5):
                page.evaluate("() => document.activeElement.blur()")
                finger_tap(cdp, x + dx, y, 14)
                page.wait_for_timeout(120)
                entered.append(page.evaluate("() => document.activeElement.matches('textarea[name=\"code\"]')"))
            assert entered == [False, True], (x, y)


def test_the_text_around_the_editor_can_still_be_selected(edit_page):
    """המכלים שמחזיקים את ה-Split View אינם ניתנים לבחירה, וכל מה שלצידם כן: אין בעמוד טקסט גלוי מחוץ ל-Split View שאי
    אפשר לסמן. ורכיב שקבע לעצמו ``user-select: none`` נשאר כך (ה-``:where`` בכלל)."""
    with _opened(edit_page, "/edit") as page:
        result = page.evaluate(
            """() => {
          const blocked = [];
          let checked = 0;
          for (const e of document.querySelectorAll('.main-content *')) {
            if (e.closest('.split-view') || !e.offsetParent) continue;
            if (![...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) continue;
            checked += 1;
            if (getComputedStyle(e).userSelect === 'none') blocked.push(e.className || e.tagName);
          }
          const own = document.createElement('div');
          own.className = 'probe-own-choice';
          const style = new CSSStyleSheet();
          style.replaceSync('.probe-own-choice { user-select: none; }');
          document.adoptedStyleSheets = [style];
          document.querySelector('.split-view').after(own);
          return {blocked, checked, own: getComputedStyle(own).userSelect,
                  frame: getComputedStyle(document.querySelector('#editForm')).userSelect};
        }"""
        )
        assert result["checked"] >= 8, "התנאי של הבדיקה: יש טקסטים מסביב לעורך"
        assert result["blocked"] == [], result
        assert result["own"] == "none" and result["frame"] == "none", result


#: גובה שורת הכפתורים, ומיקום העורך יחסית לשורה — מה שהודעה זמנית אסור לה להזיז.
ROW_AND_EDITOR = (
    "() => ({row: document.querySelector('.editor-switcher-row').getBoundingClientRect().height,"
    " cm: document.querySelector('.codemirror-container').getBoundingClientRect().top"
    " - document.querySelector('.editor-switcher').getBoundingClientRect().top})"
)

#: הכפתורים בשורה שההודעה חופפת להם — לפי ה-``class`` של הראשון בכל כפתור. ``selector`` מצמצם את הבדיקה.
NOTICE_COVERS = """(selector) => {
  const s = document.querySelector('.editor-info-status').getBoundingClientRect();
  return [...document.querySelectorAll(selector)].filter((b) => b.offsetParent).filter((b) => {
    const m = b.getBoundingClientRect();
    const across = Math.min(s.right, m.right) > Math.max(s.left, m.left);
    return across && Math.min(s.bottom, m.bottom) > Math.max(s.top, m.top);
  }).map((b) => b.className.split(' ')[0]);
}"""


#: כפתור ה-MD אחרון בשורה: הקצה שלו הוא הקצה של השורה, בצד שבו השורה נגמרת (בעמוד מימין לשמאל — השמאלי).
MD_AT_ROW_END = """() => {
  const row = document.querySelector('.editor-switcher-row');
  const md = document.querySelector('.md-toolbar-trigger').getBoundingClientRect();
  const r = row.getBoundingClientRect();
  return getComputedStyle(row).direction === 'rtl' ? Math.abs(md.left - r.left) < 2 : Math.abs(md.right - r.right) < 2;
}"""


def _set_preview(page, on: bool) -> None:
    """מדליק או מכבה את התצוגה החיה. כשהיא דלוקה, שורת הכפתורים יושבת בחצי של העורך, ולכן היא צרה."""
    state = "() => document.getElementById('livePreviewRoot').classList.contains('is-active')"
    if page.evaluate(state) != on:
        page.click('[data-action="toggle-live-preview"]')
        page.wait_for_function(f"({state})() === {'true' if on else 'false'}", timeout=10000)


def _notice(page) -> None:
    page.click(".btn-editor-select")
    page.wait_for_function(
        "document.querySelector('.editor-info-status').textContent.trim() !== ''"
    )


def test_a_notice_does_not_move_the_editor(edit_page):
    """ההודעה הזמנית צפה ברווח שבין הכפתורים לסרגל ה-MD, ולכן העורך לא זז והיא לא מכסה את כפתור ה-MD. עד התיקון
    הראשון היא ישבה בשורה משלה, שגדלה כשהטקסט הופיע (נמדד כאן: כפיקסל אחד); אחריו — במקום התווית "קיצורי מקלדת
    זמינים", שהוסרה בנובמבר 2026. בלי ההודעה הצפה, ברוחב 820 הודעה הורידה את העורך 31px; ובקצה השורה, היכן שהתווית
    הייתה, היא כיסתה את כפתור ה-MD בכל רוחב (נמדד). כל מצב נקבע כאן במפורש: שורה רחבה (התצוגה החיה כבויה), שורה
    צרה (התצוגה דלוקה, והשורה בחצי של העורך), ודף ברוחב 820. בשורה צרה ההודעה מכסה חלק מהכפתור שלפניה — זו
    ההחלטה של המשתמש — אבל לא את כפתור ה-MD."""
    page = edit_page
    assert page.evaluate(
        "() => !document.querySelector('.editor-switcher').textContent.includes('קיצורי מקלדת')"
    ), 'התווית "קיצורי מקלדת זמינים" הוסרה'
    for preview_on, covered in ((False, ".editor-switcher button"), (True, ".md-toolbar-trigger")):
        _set_preview(page, preview_on)
        assert page.evaluate(MD_AT_ROW_END), preview_on
        before = page.evaluate(ROW_AND_EDITOR)
        _notice(page)
        assert page.evaluate(ROW_AND_EDITOR) == before, preview_on
        assert page.evaluate(NOTICE_COVERS, covered) == [], preview_on

    narrow = edit_page.context.new_page()
    try:
        narrow.set_viewport_size({"width": 820, "height": 620})
        narrow.goto(f"{ORIGIN}/edit")
        narrow.wait_for_selector(".cm-editor", timeout=30000)
        before = narrow.evaluate(ROW_AND_EDITOR)
        _notice(narrow)
        assert narrow.evaluate(ROW_AND_EDITOR) == before
        assert narrow.evaluate(NOTICE_COVERS, ".md-toolbar-trigger") == []
    finally:
        narrow.close()


# ---------------------------------------------------------------------------
# סבב שלישי (אוקטובר 2026). הדף משותף לכל הבדיקות בקובץ, ולכן כל בדיקה כאן קובעת לעצמה את המסמך ואת מצב
# התצוגה, ולא נשענת על מה שבדיקה קודמת השאירה.
# ---------------------------------------------------------------------------

LONG_DOC = "# התחלה\n\n" + "\n\n".join(f"פסקה {i}" for i in range(150)) + "\n\n# סוף\n"


def _with_preview(page, text):
    page.evaluate(
        "(t) => { const v = window.editorManager.cmInstance;"
        " v.dispatch({changes: {from: 0, to: v.state.doc.length, insert: t}}); }",
        text,
    )
    if not page.evaluate(
        "() => document.getElementById('livePreviewRoot').classList.contains('is-active')"
    ):
        page.click('[data-action="toggle-live-preview"]')
    page.wait_for_function(
        "document.querySelector('[data-preview-status]').dataset.state === 'ready'", timeout=30000
    )
    page.evaluate(
        "() => document.getElementById('livePreviewRoot').scrollIntoView({block: 'start'})"
    )


#: הכיוון של העורך והעמודה שבצד הטקסט: מה מוצג, ובאיזה סדר על המסך משמאל לימין.
EDITOR_SIDES = """() => {
  const left = (s) => document.querySelector(s).getBoundingClientRect().left;
  const parts = [['numbers', left('.cm-lineNumbers')], ['fold', left('.cm-foldGutter')], ['text', left('.cm-content')]];
  return {
    numbers: document.querySelectorAll('.cm-lineNumbers').length,
    fold: document.querySelectorAll('.cm-foldGutter').length,
    direction: getComputedStyle(document.querySelector('.cm-content')).direction,
    marked: document.querySelector('.codemirror-container').classList.contains('codemirror-container--rtl'),
    order: parts.sort((a, b) => a[1] - b[1]).map((p) => p[0]),
  };
}"""

#: Markdown: המספר בקצה הימני, והחץ בינו לבין הטקסט. קוד: אותו דבר בתמונת ראי.
MARKDOWN_SIDES = {
    "numbers": 1, "fold": 1, "direction": "rtl", "marked": True, "order": ["text", "fold", "numbers"],
}
CODE_SIDES = {
    "numbers": 1, "fold": 1, "direction": "ltr", "marked": False, "order": ["numbers", "fold", "text"],
}


def test_a_code_file_keeps_its_editor_left_to_right(edit_page):
    """קובץ שאינו Markdown נשאר בדיוק כמו שהיה: משמאל לימין, המספרים משמאל והחץ ליד הטקסט — וגם העורך הפשוט."""
    with _opened(edit_page, "/edit-code") as page:
        assert page.evaluate(EDITOR_SIDES) == CODE_SIDES
        assert page.evaluate(TEXTAREA_SIDE) == CODE_TEXTAREA


def test_the_edit_page_keeps_its_gutter_direction_and_toggle(edit_page):
    """מה שהשתנה בעורך הציבורי בלבד נשאר כאן כמו שהיה: מספרי שורות וחיצי קיפול, והכפתור "Live Preview" עם
    ``aria-pressed``. ומה שמשותף השתנה גם כאן: העורך של קובץ Markdown מימין לשמאל, בתצוגה החיה אין ``¶``, ואין קו
    בין הפאנלים.
    """
    page = edit_page
    _with_preview(page, "# כותרת\n\n## משנה\n\nטקסט\n")
    state = page.evaluate(
        """() => ({
      pressed: document.querySelector('.split-toggle').getAttribute('aria-pressed'),
      label: document.querySelector('.split-toggle__text').textContent.trim(),
      pilcrows: document.querySelectorAll('[data-preview-canvas] .header-anchor').length,
      divider: !!document.querySelector('.split-resizer'),
    })"""
    )
    assert page.evaluate(EDITOR_SIDES) == MARKDOWN_SIDES
    assert state == {
        "pressed": "true",
        "label": "Live Preview",
        "pilcrows": 0,
        "divider": False,
    }, state


#: העורך הפשוט: מה שכתוב עליו, ומה שהדפדפן מחשב. הסגנון שעל האלמנט עצמו גובר על המחלקה, ולכן שניהם.
TEXTAREA_SIDE = """() => {
  const ta = document.querySelector('textarea[name="code"]'), s = getComputedStyle(ta);
  return {dir: ta.getAttribute('dir'), direction: s.direction, align: s.textAlign};
}"""
MARKDOWN_TEXTAREA = {"dir": "rtl", "direction": "rtl", "align": "start"}
CODE_TEXTAREA = {"dir": "ltr", "direction": "ltr", "align": "left"}


def _switch_by_select(page, kind):
    page.select_option("#languageSelect", {"markdown": "markdown", "code": "python"}[kind])


def _switch_by_name(page, kind):
    page.fill("#fileNameInput", {"markdown": "notes.md", "code": "notes.py"}[kind])


@pytest.mark.parametrize("switch", [_switch_by_select, _switch_by_name], ids=["language", "file-name"])
def test_the_direction_follows_the_language_and_keeps_the_editor_state(edit_page, switch):
    """Markdown ← Python ← Markdown, דרך תיבת השפה ודרך שם הקובץ: הכיוון, צד המספרים והעורך הפשוט מתחלפים יחד, ו"בטל",
    הסמן והגלילה נשמרים. הטקסט לא משתנה, ולכן אין אירוע ``input`` — הסימן שהטיוטה וההודעה "אין חיבור לשרת" מחכות לו.
    שם שנגמר ב-``.py`` מחליף את השפה רק כשהמשתמש לא בחר אותה בעצמו, ולכן כל דרך נבדקת בדף משלה."""
    with _opened(edit_page, "/edit") as page:
        page.evaluate(
            """() => {
          const v = window.editorManager.cmInstance;
          v.dispatch({changes: {from: 0, insert: 'נוסף. '}, selection: {anchor: 4}, userEvent: 'input.type'});
        }"""
        )
        page.wait_for_timeout(300)  # הסנכרון ל-textarea מושהה ב-100ms, והאירוע שלו לא שייך להחלפה
        page.evaluate(
            """() => {
          window.__inputs = 0;
          document.querySelector('textarea[name="code"]').addEventListener('input', () => { window.__inputs += 1; });
          window.editorManager.cmInstance.scrollDOM.scrollTop = 200;
        }"""
        )
        page.wait_for_timeout(100)
        state = """() => { const v = window.editorManager.cmInstance; return {
          text: v.state.doc.toString(), caret: v.state.selection.main.head,
          undo: window.CodeMirror6.undoDepth(v.state), top: Math.round(v.scrollDOM.scrollTop), inputs: window.__inputs }; }"""
        before = page.evaluate(state)
        assert before["undo"] == 1 and before["caret"] == 4 and before["top"] == 200, before
        assert page.evaluate(EDITOR_SIDES) == MARKDOWN_SIDES

        for kind, sides, textarea in (
            ("code", CODE_SIDES, CODE_TEXTAREA),
            ("markdown", MARKDOWN_SIDES, MARKDOWN_TEXTAREA),
        ):
            switch(page, kind)
            page.wait_for_timeout(200)
            assert page.evaluate(EDITOR_SIDES) == sides, kind
            assert page.evaluate(TEXTAREA_SIDE) == textarea, kind
            assert page.evaluate(state) == before, kind
            # והתוסף נכנס ויוצא יחד עם המחלקה: השורות באנגלית שב-``CODE`` מבודדות רק בעורך של Markdown
            isolated = page.evaluate("() => document.querySelectorAll('.cm-line [dir=\"ltr\"]').length")
            assert (isolated > 0) == (kind == "markdown"), (kind, isolated)
        page.click(".btn-editor-undo")
        assert page.evaluate("() => window.editorManager.cmInstance.state.doc.toString()") == CODE


def test_the_simple_editor_changes_its_direction_too(edit_page):
    """בעורך הפשוט אין CodeMirror, ולכן ``updateLanguage`` יוצא מוקדם — והכיוון של ה-textarea מתעדכן לפני היציאה.
    ובחזרה לעורך המתקדם הוא נבנה לפי השפה של עכשיו."""
    with _opened(edit_page, "/edit") as page:
        try:
            page.click(".btn-switch-editor")
            page.wait_for_function("window.editorManager.currentEditor === 'simple'", timeout=10000)
            assert page.evaluate(TEXTAREA_SIDE) == MARKDOWN_TEXTAREA
            _switch_by_select(page, "code")
            assert page.evaluate(TEXTAREA_SIDE) == CODE_TEXTAREA
            _switch_by_select(page, "markdown")
            assert page.evaluate(TEXTAREA_SIDE) == MARKDOWN_TEXTAREA
            _switch_by_select(page, "code")
            page.click(".btn-switch-editor")
            page.wait_for_selector(".cm-editor", timeout=10000)
            assert page.evaluate(EDITOR_SIDES) == CODE_SIDES
        finally:
            _forget_editor_choice(page)


def test_the_upload_page_turns_right_to_left_with_its_placeholder(edit_page):
    """עמוד ההעלאה נפתח בלי שפה, ולכן משמאל לימין. שם שנגמר ב-``.md`` הופך את העורך, וגם את ה-placeholder של העורך
    הפשוט, שהיישור שלו מוצהר בכלל נפרד."""
    with _opened(edit_page, "/upload-page") as page:
        placeholder = "() => getComputedStyle(document.querySelector('textarea[name=\"code\"]'), '::placeholder').textAlign"
        assert page.evaluate(EDITOR_SIDES) == CODE_SIDES
        assert page.evaluate(placeholder) == "left"
        page.fill('input[name="file_name"]', "notes.md")
        page.wait_for_timeout(200)
        assert page.evaluate("() => document.getElementById('languageSelect').value") == "markdown"
        assert page.evaluate(EDITOR_SIDES) == MARKDOWN_SIDES
        assert page.evaluate(TEXTAREA_SIDE) == MARKDOWN_TEXTAREA
        assert page.evaluate(placeholder) == "start"


def test_a_language_picked_while_the_editor_loads_is_not_lost(edit_page):
    """המשתמש בוחר Markdown לפני ש-``codemirror.local.js`` סיים להיטען. עד 27.12.2026 הבחירה הלכה לאיבוד: הטופס חיבר את
    תיבת השפה לעורך רק אחרי שהוא עלה, והעורך נשאר בשפה הקודמת — בלי צבעים, ועכשיו גם בכיוון הלא נכון."""
    page = edit_page.context.new_page()
    held = []
    page.route(lambda url: urlsplit(url).path.endswith("/codemirror.local.js"), lambda route: held.append(route))
    try:
        page.goto(f"{ORIGIN}/edit-code", wait_until="domcontentloaded")  # ``load`` מחכה לקובץ המעוכב
        page.wait_for_selector(".editor-loading", timeout=30000)
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(50)
        assert held and page.evaluate("() => !window.editorManager.cmInstance"), "התנאי: העורך עוד נטען"
        page.select_option("#languageSelect", "markdown")
        held[0].fallback()
        page.wait_for_selector(".cm-editor", timeout=30000)
        page.wait_for_function("window.editorManager.isLoading === false", timeout=10000)
        assert page.evaluate(EDITOR_SIDES) == MARKDOWN_SIDES
        # והמנתח של Markdown באמת פעיל, ולא רק הכיוון: כותרת צבועה ככותרת
        assert page.evaluate("() => !!document.querySelector('.cm-line .tok-heading')")
    finally:
        page.close()


def test_a_language_that_never_arrives_does_not_hold_the_editor(edit_page):
    """כשהעורך נטען מה-CDN, גם התמיכה בשפה מגיעה מהרשת. שפה שנבחרה בזמן הבנייה מצטרפת אחרי שהעורך עומד, והאתחול לא מחכה לה:
    רשת ששותקת הייתה משאירה את "טוען עורך..." לתמיד. וגם לא תקרת זמן שזורקת — היא הייתה מפילה עורך שעובד לעורך הפשוט.
    ה-CDN מדומה: הערכה מחכה לבדיקה, והתמיכה ב-Markdown לא מגיעה לעולם."""
    page = edit_page.context.new_page()
    page.add_init_script(
        """Object.defineProperty(window, 'CodeMirror6', {configurable: true, get: () => undefined, set: (api) => {
          const support = api.getLanguageSupport;
          api.getLanguageSupport = (name) => (name === 'markdown' ? new Promise(() => {}) : support(name));
          api.getTheme = () => new Promise((resolve) => { window.__theme = () => resolve([]); });
          Object.defineProperty(window, 'CodeMirror6', {configurable: true, writable: true, value: api});
        }});"""
    )
    try:
        page.goto(f"{ORIGIN}/edit-code")
        page.wait_for_function("typeof window.__theme === 'function'", timeout=30000)
        page.select_option("#languageSelect", "markdown")
        page.evaluate("() => window.__theme()")
        page.wait_for_selector(".cm-editor", timeout=10000)
        page.wait_for_function("window.editorManager.isLoading === false", timeout=5000)
        state = page.evaluate(
            """() => ({editor: window.editorManager.currentEditor, loading: !!document.querySelector('.editor-loading'),
              saved: localStorage.getItem('preferredEditor'), text: window.editorManager.cmInstance.state.doc.length > 0})"""
        )
        assert state == {"editor": "codemirror", "loading": False, "saved": None, "text": True}, state
    finally:
        page.close()


def test_without_the_direction_extension_the_whole_editor_stays_left_to_right(edit_page):
    """כשהחבילה המקומית לא עלתה והעורך נטען מה-CDN, תוסף הכיוון חסר. אז גם המחלקה לא נכנסת, והעורך כולו משמאל לימין עם
    אזהרה — ולא עורך מימין לשמאל שבו גם הקוד הפוך. ה-CDN עצמו לא זמין כאן: התוסף נמחק מהחבילה ברגע שהיא נרשמת."""
    page = edit_page.context.new_page()
    warnings = []
    page.on("console", lambda message: warnings.append(message.text) if message.type == "warning" else None)
    page.add_init_script(
        """Object.defineProperty(window, 'CodeMirror6', {configurable: true, get: () => undefined, set: (api) => {
          delete api.rtlExceptCodeBlocks;
          Object.defineProperty(window, 'CodeMirror6', {configurable: true, writable: true, value: api});
        }});"""
    )
    try:
        page.goto(f"{ORIGIN}/edit")
        page.wait_for_selector(".cm-editor", timeout=30000)
        assert page.evaluate(EDITOR_SIDES) == CODE_SIDES
        assert page.evaluate(TEXTAREA_SIDE) == MARKDOWN_TEXTAREA, "לעורך הפשוט לא חסר כלום"
        assert any("rtlExceptCodeBlocks is missing" in text for text in warnings), warnings
    finally:
        page.close()


#: הקו שבין מספרי השורות לטקסט: העובי והצבע של כל צד, והצד שבו הטקסט.
GUTTER_LINE = """() => {
  const g = document.querySelector('.cm-gutters'), s = getComputedStyle(g);
  const text = document.querySelector('.cm-content').getBoundingClientRect().left < g.getBoundingClientRect().left ? 'Left' : 'Right';
  const outer = text === 'Left' ? 'Right' : 'Left';
  return {text: [s['border' + text + 'Width'], s['border' + text + 'Color']], outer: s['border' + outer + 'Width']};
}"""


@pytest.mark.parametrize("theme,width", [("custom", "1px"), ("high-contrast", "2px")])
def test_the_gutter_line_is_on_the_text_side(edit_page, theme, width):
    """הקו נכתב ב-CSS כ-``border-right``, ולכן בעורך מימין לשמאל הוא יצא בקצה החיצוני (נמדד). הוא עובר לצד הטקסט, באותו
    עובי ובאותו צבע כמו בקובץ קוד. ``custom`` בלי משתנים — רק כדי שהערכה המובנית של CodeMirror תהיה זו שמציירת את הקו."""
    set_theme = """([t, line]) => {
      const r = document.documentElement;
      r.setAttribute('data-theme', t);
      if (line) r.style.setProperty('--code-border', line); else r.style.removeProperty('--code-border');
      return window.editorManager.updateTheme('dark');
    }"""
    colour = "rgb(12, 34, 56)" if theme == "custom" else "rgb(255, 255, 255)"
    for path in ("/edit", "/edit-code"):
        with _opened(edit_page, path) as page:
            page.evaluate(set_theme, [theme, colour if theme == "custom" else None])
            page.wait_for_timeout(350)  # ה-``transition`` של הצבעים
            assert page.evaluate(GUTTER_LINE) == {"text": [width, colour], "outer": "0px"}, path


#: לכל תו בשורה — המרכז שלו כפי שצויר, המיקום ש-CodeMirror מחשב ללחיצה עליו, והקצה שבו הוא מצייר סמן לפניו.
LINE_GEOMETRY = """(text) => {
  const v = window.editorManager.cmInstance;
  const at = v.state.doc.toString().indexOf(text);
  const line = v.state.doc.lineAt(at);
  const el = v.domAtPos(line.from).node;
  const lineEl = (el.nodeType === 1 ? el : el.parentElement).closest('.cm-line');
  const walk = document.createTreeWalker(lineEl, NodeFilter.SHOW_TEXT);
  const chars = [];
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    for (let i = 0; i < n.data.length; i += 1) {
      const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 1);
      const b = r.getBoundingClientRect();
      chars.push({c: n.data[i], left: b.left, right: b.right, y: b.top + b.height / 2});
    }
  }
  const box = lineEl.getBoundingClientRect(), pad = getComputedStyle(lineEl);
  return {
    from: line.from, text: line.text,
    chars: chars.map((c, i) => ({...c, caret: v.coordsAtPos(line.from + i, 1).left,
      hit: v.posAtCoords({x: c.left + (c.right - c.left) * 0.25, y: c.y}) - line.from})),
    gap: box.right - parseFloat(pad.paddingRight) - Math.max(...chars.map((c) => c.right)),
  };
}"""


def test_an_english_line_keeps_its_period_and_the_caret_follows_what_is_drawn(edit_page):
    """שורה באנגלית: הנקודה אחרי המשפט, סימני ה-Markdown בקצה הימני, והשורה מיושרת לימין. והסמן, הלחיצה, החצים
    וההקלדה לפי מה שמצויר — ``dir`` על האלמנט לבדו היה מסדר את הטקסט, ו-CodeMirror היה ממשיך לחשב לפי הסדר הישן."""
    with _opened(edit_page, "/edit") as page:
        doc = "שורה ראשונה\n\n- [x] It is short.\n\nCodeKeeper הוא כלי.\n\n```\nnpm install.\n```\n\n| It is. | b |\n"
        page.evaluate(
            "(t) => { const v = window.editorManager.cmInstance;"
            " v.dispatch({changes: {from: 0, to: v.state.doc.length, insert: t}}); }",
            doc,
        )
        page.wait_for_timeout(300)
        line = page.evaluate(LINE_GEOMETRY, "It is short.")
        prefix = len("- [x] ")
        sentence = line["chars"][prefix:]
        assert "".join(c["c"] for c in sentence) == "It is short."
        lefts = [c["left"] for c in sentence]
        assert lefts == sorted(lefts), "המשפט משמאל לימין, והנקודה בסופו"
        assert line["chars"][0]["left"] > sentence[-1]["right"], "סימן הרשימה בקצה הימני"
        assert abs(line["gap"]) <= 1, line["gap"]
        for i, c in enumerate(sentence):
            assert abs(c["caret"] - c["left"]) <= 1, (i, c)
            assert c["hit"] == prefix + i, (i, c)

        # לחיצה אמיתית על תחילת ה-s של short, חץ ימינה, והקלדה
        s = line["text"].index("short")
        target = line["chars"][s]
        page.mouse.click(target["left"] + 1, target["y"])
        head = "() => window.editorManager.cmInstance.state.selection.main.head"
        assert page.evaluate(head) == line["from"] + s
        page.keyboard.press("ArrowRight")
        assert page.evaluate(head) == line["from"] + s + 1, "חץ ימינה מתקדם במשפט"
        page.keyboard.press("ArrowLeft")
        page.keyboard.type("very ")
        assert "- [x] It is very short." in page.evaluate("() => window.editorManager.cmInstance.state.doc.toString()")

        # אות עברית אחת — השורה כמו שהייתה; בלוק קוד ושורה של טבלה — בלי בידוד
        isolated = """() => [...document.querySelectorAll('.cm-line')].filter((l) => l.querySelector('span[dir="ltr"]'))
          .map((l) => l.textContent)"""
        assert page.evaluate(isolated) == ["- [x] It is very short."]
        mixed = page.evaluate(LINE_GEOMETRY, "CodeKeeper הוא")["chars"]
        assert mixed[0]["left"] > mixed[-1]["left"], "שורה עם עברית נשארת מימין לשמאל"


#: כתובת בעורך, ומה שנראה על המסך משמאל לימין. ``shown_rtl`` — מילה בעברית כפי שהיא נראית בקריאה משמאל.
SITE = "https://example.com/"
HEBREW_URL = f"{SITE}תחקור-איך-נבנה/אוטומציה-בקלות"
SHOWN_HEBREW_URL = f"{SITE}{shown_rtl('תחקור-איך-נבנה')}/{shown_rtl('אוטומציה-בקלות')}"
#: חלק מעורב שמתחיל באנגלית: רק הכיוון של הקטע הפנימי קובע שהוא נקרא מימין לשמאל, ולא האות הראשונה שבו.
MIXED_URL = f"{SITE}Markdown-מדריך-בעברית/docs"
URL_LINES = {
    f"ראו {MIXED_URL} כאן": f"{shown_rtl('כאן')} {SITE}{shown_rtl('מדריך-בעברית')}-Markdown/docs {shown_rtl('ראו')}",
    f"ראו {HEBREW_URL} כאן": f"{shown_rtl('כאן')} {SHOWN_HEBREW_URL} {shown_rtl('ראו')}",
    f"ראו {SITE}docs/ כאן": f"{shown_rtl('כאן')} {SITE}docs/ {shown_rtl('ראו')}",
    # היעד של קישור עם תווית: הסוגריים שייכים לשורה, ולכן הסוגר משמאל לכתובת. אלה התווים עצמם, והדפדפן מצייר אותם בראי.
    f"[כאן]({SITE}docs/) בסוף": f"{shown_rtl('בסוף')} ){SITE}docs/(]{shown_rtl('כאן')}[",
    # שורה של טבלה לא מסומנת כשורה, אבל הכתובת שבה כן — גם כשאין בשורה עברית
    f"| {SITE}docs/ | b |": f"| b | {SITE}docs/ |",
}
#: בקרה לכל אחת מהן: אותה שורה בלי הסימונים, כמו שהיא נראתה עד התיקון.
WITHOUT_ISOLATES_JS = """(text) => {
  const rowsOf = """ + SHOWN_ROWS_JS + """;
  const line = [...document.querySelectorAll('.cm-line')].find((l) => l.textContent === text);
  const plain = line.cloneNode(false);
  plain.textContent = text;
  line.after(plain);
  const shown = rowsOf(plain).map((r) => r.text);
  plain.remove();
  return shown;
}"""
SHOWN_LINE_JS = """(text) => {
  const line = [...document.querySelectorAll('.cm-line')].find((l) => l.textContent === text);
  return line ? (""" + SHOWN_ROWS_JS + """)(line).map((r) => r.text) : null;
}"""
EDITOR_TEXT_JS = "() => window.editorManager.cmInstance.state.doc.toString()"
CARET_JS = """() => { const v = window.editorManager.cmInstance, s = v.state.selection.main;
  return {head: s.head, x: v.coordsAtPos(s.head, s.assoc || 1).left}; }"""


def test_an_address_in_a_hebrew_line_reads_from_left_to_right_and_the_caret_follows(edit_page):
    """כתובת בתוך שורה בעברית: משמאל לימין, וכל חלק עברי בה מימין לשמאל, כמו בתצוגה. והסמן, הלחיצה, החצים וההקלדה לפי מה
    שמצויר, גם בחלק העברי — קטע מבודד בתוך קטע מבודד."""
    with _opened(edit_page, "/edit", size=(1400, 1100)) as page:
        block = f"ראו {SITE}קוד/בלוק כאן"
        _set_text(page, "\n\n".join(["ראו CodeKeeper כאן", *URL_LINES, f"```js\n{block}\n```"]) + "\n")
        page.wait_for_timeout(300)
        for text, shown in URL_LINES.items():
            assert page.evaluate(SHOWN_LINE_JS, text) == [shown], text
            assert page.evaluate(WITHOUT_ISOLATES_JS, text) != [shown], f"בקרה: בלי הסימון הסדר חייב לצאת אחר — {text}"
        assert page.evaluate(
            "() => [...document.querySelectorAll('.cm-line[dir=\"ltr\"]')].some((l) => l.querySelector('span[dir]'))"
        ) is False, "שורה של בלוק קוד לא מסומנת — כמו בתצוגה"

        # הסמן והלחיצה, אות אחר אות. באות שנקראת משמאל לימין הסמן שלפניה בקצה השמאלי שלה; בעברית — בימני. רק אות ששתי
        # השכנות שלה מאותו כתב: בקצה של רצף, אותה נקודה על המסך היא של שני מיקומים בטקסט, והדפדפן בוחר ביניהם.
        for url in (HEBREW_URL, MIXED_URL):
            line = page.evaluate(LINE_GEOMETRY, url)
            assert line["chars"][0]["y"] < 1080, "השורה בתוך המסך: מתחת לו הדפדפן לא עונה מה יש בנקודה"
            start = line["text"].index(url)
            inner = [m.start() + start + 1 for m in re.finditer(r"(?=[א-ת]{3}|[A-Za-z]{3})", url)]
            assert len(inner) > 20, inner
            for i in inner:
                c = line["chars"][i]
                hebrew = "א" <= c["c"] <= "ת"
                assert abs(c["caret"] - (c["right"] if hebrew else c["left"])) <= 1, (url, i, c)
                assert c["hit"] == (i + 1 if hebrew else i), (url, i, c)
        line = page.evaluate(LINE_GEOMETRY, HEBREW_URL)
        start = line["text"].index(HEBREW_URL)
        # ובקצה השמאלי של הכתובת — כמו בקצה של כל מילה באנגלית בשורה בעברית, בלי שום סימון
        word = page.evaluate(LINE_GEOMETRY, "CodeKeeper")
        at = word["text"].index("CodeKeeper")
        assert word["chars"][at]["hit"] - at == len("CodeKeeper"), "בקרה: כך הדפדפן מכריע בקצה של קטע כזה"
        assert line["chars"][start]["hit"] - start == len(HEBREW_URL)

        # לחיצה אחרי התו הראשון, וחץ ימינה: הסמן זז ימינה בכל לחיצה, נכנס לכל חלק בעברית ויוצא ממנו, עד הקצה של הכתובת
        for url in (HEBREW_URL, MIXED_URL):
            here = page.evaluate(LINE_GEOMETRY, url)
            first = here["chars"][here["text"].index(url)]
            origin = here["from"] + here["text"].index(url)
            page.mouse.click(first["right"] - 1, first["y"])
            caret = page.evaluate(CARET_JS)
            assert caret["head"] == origin + 1, url
            xs = [caret["x"]]
            for _ in range(len(url) - 1):
                page.keyboard.press("ArrowRight")
                xs.append(page.evaluate(CARET_JS)["x"])
            assert all(b > a for a, b in zip(xs, xs[1:])), (url, xs)
            right = max(c["right"] for c in here["chars"][origin - here["from"]:origin - here["from"] + len(url)])
            assert abs(xs[-1] - right) <= 1, f"לחיצה אחת לכל תו, בלי לדלג ובלי להיתקע: {url} {xs[-1]} {right}"

        # לחיצה באמצע חלק עברי, והקלדה: האותיות נכנסות במקום שנלחץ
        at = line["text"].index("נבנה")
        target = line["chars"][at]
        page.mouse.click(target["right"] - 1, target["y"])
        page.keyboard.type("כבר-")
        assert f"ראו {SITE}תחקור-איך-כבר-נבנה/אוטומציה-בקלות כאן" in page.evaluate(EDITOR_TEXT_JS)


def test_an_address_typed_into_a_hebrew_line_keeps_its_order_and_its_text(edit_page):
    """הקלדה של כתובת תו אחר תו: הסימון נבנה מחדש בכל תו, והטקסט נשאר מה שהוקלד. ונקודה בסוף המשפט נשארת של המשפט."""
    with _opened(edit_page, "/edit") as page:
        _set_text(page, "ראו \n")
        page.evaluate("() => { const v = window.editorManager.cmInstance; v.dispatch({selection: {anchor: 4}}); v.focus(); }")
        page.keyboard.type(f"{SITE}מדריך/docs/.")
        page.wait_for_timeout(200)
        text = f"ראו {SITE}מדריך/docs/."
        assert page.evaluate(EDITOR_TEXT_JS) == f"{text}\n"
        assert page.evaluate(SHOWN_LINE_JS, text) == [f".{SITE}{shown_rtl('מדריך')}/docs/ {shown_rtl('ראו')}"]


#: כתובת ארוכה כמו שהיא מועתקת מהדפדפן: העברית שבה מקודדת, והיא נשברת לכמה שורות בעורך.
LONG_URL = f"{SITE}#/{quote('אוטומציה-בקלות')}/{quote('תחקור-איך-נבנה-הכרטיס-של-וניל-וסוכר')}"
LONG_HEBREW_URL = f"{SITE}{'/'.join(['אוטומציה-בקלות', 'תחקור-איך-נבנה-הכרטיס-של-וניל'] * 4)}"
SHORT_URL = f"{SITE}short/"
#: הקצוות של כל שורה על המסך, של שורה אחת בעורך, ביחס לאזור הטקסט של העורך
ROW_GAPS_JS = """(text) => {
  const line = [...document.querySelectorAll('.cm-line')].find((l) => l.textContent === text);
  const area = document.querySelector('.cm-content').getBoundingClientRect();
  return (""" + SHOWN_ROWS_JS + """)(line).map((r) => ({left: Math.round(r.left - area.left), right: Math.round(area.right - r.right)}));
}"""
#: בוחר טקסט, ומחזיר את התווים שנצבעו: מרכז האות בתוך אחד המלבנים שמצוירים מתחת לטקסט
PAINTED_JS = """async ([text, from, to]) => {
  const v = window.editorManager.cmInstance, at = v.state.doc.toString().indexOf(text);
  v.focus();
  v.dispatch({selection: {anchor: at + from, head: at + to}});
  await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
  const painted = [...document.querySelectorAll('.cm-selectionBackground')].map((e) => e.getBoundingClientRect());
  const walk = document.createTreeWalker([...document.querySelectorAll('.cm-line')].find((l) => l.textContent === text), NodeFilter.SHOW_TEXT);
  let out = '';
  for (let n = walk.nextNode(); n; n = walk.nextNode()) for (let i = 0; i < n.data.length; i += 1) {
    const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 1);
    const b = [...r.getClientRects()].pop(), x = (b.left + b.right) / 2, y = (b.top + b.bottom) / 2;
    if (painted.some((p) => p.left <= x && x <= p.right && p.top <= y && y <= p.bottom)) out += n.data[i];
  }
  return out;
}"""


def test_a_line_that_is_an_address_starts_on_the_left_when_it_wraps(edit_page):
    """שורה שכולה כתובת, כמו כתובת בתצוגה: כשהיא נשברת כל שורה מתחילה משמאל, וקצרה נשארת בימין, בקו של שאר הטקסט. וכל שורה
    שיש בה עוד משהו — סימן של רשימה, משפט, טבלה, כתובת שנייה, בלוק קוד — נשארת כמו שהייתה."""
    on_the_left = [LONG_URL, f".{LONG_URL}", f"**{LONG_URL}**", LONG_HEBREW_URL, f"{LONG_HEBREW_URL}."]
    as_before = [f"- {LONG_URL}", f"> {LONG_URL}", f"הנה {LONG_URL} וזהו", f"| {LONG_URL} |", f"{LONG_URL} {SHORT_URL}"]
    in_code = f"{LONG_URL}?code"
    with _opened(edit_page, "/edit", size=(1000, 1600)) as page:
        _set_text(page, "\n\n".join(["שורה בעברית", SHORT_URL, *on_the_left, *as_before, f"```\n{in_code}\n```"]) + "\n")
        page.wait_for_timeout(300)
        rows = {text: page.evaluate(ROW_GAPS_JS, text) for text in ["שורה בעברית", SHORT_URL, *on_the_left, *as_before]}
        assert all(len(rows[text]) > 1 for text in [*on_the_left, *as_before]), "התנאי של הבדיקה: הכתובות נשברות"
        for text in on_the_left:
            assert {row["left"] for row in rows[text]} == {6}, (text, rows[text])
        hebrew = rows["שורה בעברית"][0]["right"]
        assert [row["right"] for row in rows[SHORT_URL]] == [hebrew], rows[SHORT_URL]
        assert rows[SHORT_URL][0]["left"] > 100, "בקרה: הכתובת הקצרה באמת קצרה מהשורה"
        for text in as_before:
            assert {row["right"] for row in rows[text]} == {hebrew}, (text, rows[text])
        assert page.evaluate("() => document.querySelectorAll('.cm-url-line').length") == len(on_the_left) + 1


def test_a_selection_inside_a_wrapped_address_is_painted_on_exactly_what_is_selected(edit_page):
    """סימון של חלק מכתובת שנשברת נצבע על מה שנבחר ועליו בלבד, בשורה אחת ובכמה שורות. כשהשורה הייתה מימין לשמאל, החלק
    שבשורה הראשונה של הסימון לא נצבע."""
    with _opened(edit_page, "/edit", size=(1000, 900)) as page:
        _set_text(page, f"שורה בעברית\n\n{LONG_URL}\n")
        page.wait_for_timeout(300)
        for start, end in ((0, len(LONG_URL)), (5, 20), (40, 130), (60, 200), (100, 230), (3, len(LONG_URL) - 3)):
            assert page.evaluate(PAINTED_JS, [LONG_URL, start, end]) == LONG_URL[start:end], (start, end)


def test_the_caret_in_a_wrapped_address_follows_what_is_drawn(edit_page):
    """הסמן, הלחיצה והחצים בכתובת שנצמדה לשמאל: כל אות במקום שלה, ולמעלה, למטה, ``Home`` ו-``End`` בתוך השורה שרואים."""
    with _opened(edit_page, "/edit", size=(1000, 1100)) as page:
        _set_text(page, f"שורה בעברית\n\n{LONG_URL}\n")
        page.wait_for_timeout(300)
        line = page.evaluate(LINE_GEOMETRY, LONG_URL)
        assert line["chars"][-1]["y"] < 1080, "השורה בתוך המסך: מתחת לו הדפדפן לא עונה מה יש בנקודה"
        for i, c in enumerate(line["chars"]):
            assert abs(c["caret"] - c["left"]) <= 1 and c["hit"] == i, (i, c)
        ys = [c["y"] for c in line["chars"]]
        rows = sorted(set(ys))
        assert len(rows) > 2, "התנאי של הבדיקה: לפחות שלוש שורות על המסך"
        second = [i for i, y in enumerate(ys) if y == rows[1]]
        at = second[10]
        page.mouse.click(line["chars"][at]["left"] + 1, rows[1])

        def head_after(*keys: str) -> int:
            for key in keys:
                page.keyboard.press(key)
            return page.evaluate(CARET_JS)["head"] - line["from"]

        assert head_after() == at
        down = head_after("ArrowDown")
        assert ys[down] == rows[2] and abs(line["chars"][down]["left"] - line["chars"][at]["left"]) <= 10, down
        assert head_after("ArrowUp") == at
        assert head_after("ArrowRight") == at + 1 and head_after("ArrowLeft") == at
        assert head_after("Home") == second[0]
        assert head_after("End") == second[-1] + 1


def test_the_active_line_is_painted_across_the_editor_also_on_a_short_address(edit_page):
    """הפס של השורה הפעילה באותו צבע מקצה לקצה, גם בכתובת קצרה, שהקופסה שלה רק ברוחב של הטקסט. ובלי שהעורך ייגלל לצדדים."""
    with _opened(edit_page, "/edit", size=(1000, 900)) as page:
        _set_text(page, f"שורה בעברית\n\n{SHORT_URL}\n")

        def colours(text: str) -> tuple:
            spot = page.evaluate(
                "async (t) => { const v = window.editorManager.cmInstance; v.focus();"
                " v.dispatch({selection: {anchor: v.state.doc.toString().indexOf(t)}});"
                " await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));"
                " const row = [...document.querySelectorAll('.cm-line')].find((e) => e.textContent === t);"
                # הצילום הוא של מה שבמסך, והעורך יושב מתחת לשדות של הטופס.
                " row.scrollIntoView({block: 'center'});"
                " const l = row.getBoundingClientRect();"
                " const s = document.querySelector('.cm-scroller');"
                " return {left: document.querySelector('.cm-content').getBoundingClientRect().left, top: l.top, bottom: l.bottom,"
                " scrolls: s.scrollWidth - s.clientWidth}; }", text)
            assert spot["scrolls"] == 0, spot
            y = round((spot["top"] + spot["bottom"]) / 2)
            shots = [page.screenshot(clip={"x": round(spot["left"]) + x, "y": y + dy, "width": 1, "height": 1})
                     for x, dy in ((2, 0), (150, 0), (300, 0), (150, 24))]
            return tuple(hashlib.sha256(shot).hexdigest()[:8] for shot in shots)

        hebrew, address = colours("שורה בעברית"), colours(SHORT_URL)
        assert hebrew[0] == hebrew[1] == hebrew[2] != hebrew[3], f"בקרה: לשורה הפעילה יש צבע משלה {hebrew}"
        assert address == hebrew


def test_an_address_moves_to_the_left_only_once_it_wraps_and_back_when_text_joins_it(edit_page):
    """הקלדה: כתובת קצרה בימין, וכשהיא נשברת היא עוברת לשמאל; מילה שנוספת אחריה הופכת את השורה למשפט. והטקסט הוא מה שהוקלד."""
    with _opened(edit_page, "/edit", size=(1000, 900)) as page:
        _set_text(page, "\n")
        page.evaluate("() => { const v = window.editorManager.cmInstance; v.dispatch({selection: {anchor: 0}}); v.focus(); }")
        page.keyboard.type(SHORT_URL)
        assert page.evaluate(ROW_GAPS_JS, SHORT_URL)[0]["right"] == 6
        page.keyboard.type("x" * 200)
        typed = SHORT_URL + "x" * 200
        rows = page.evaluate(ROW_GAPS_JS, typed)
        assert len(rows) > 1 and {row["left"] for row in rows} == {6}, rows
        page.keyboard.type(" כאן")
        assert {row["right"] for row in page.evaluate(ROW_GAPS_JS, f"{typed} כאן")} == {6}
        assert page.evaluate(EDITOR_TEXT_JS) == f"{typed} כאן\n"


PANEL_HEIGHTS = """() => {
  const h = (s) => Math.round(document.querySelector(s).getBoundingClientRect().height);
  return {panels: h('.split-panels'), editor: h('.codemirror-container'), preview: h('.split-preview-canvas')};
}"""


def test_an_empty_document_keeps_the_panels_full_height(edit_page):
    """מחיקה של כל הטקסט לא מכווצת את העורך ואת התצוגה. עד התיקון הגובה נקבע לפי אורך התוכן: אזור הפאנלים ירד
    מ-560px ל-280px, והעורך מ-369px ל-89px (נמדד בחלון 1100x760)."""
    page = edit_page
    _with_preview(page, LONG_DOC)
    before = page.evaluate(PANEL_HEIGHTS)
    page.evaluate(
        "() => { const v = window.editorManager.cmInstance;"
        " v.dispatch({changes: {from: 0, to: v.state.doc.length, insert: ''}}); }"
    )
    page.wait_for_function(
        "document.querySelector('[data-preview-canvas]').textContent.includes('אין תוכן')",
        timeout=10000,
    )
    assert page.evaluate(PANEL_HEIGHTS) == before, before


SCROLL_STATE = """() => {
  const canvas = document.querySelector('.split-preview-canvas');
  return {editorTop: Math.round(document.querySelector('.cm-scroller').scrollTop),
          previewTop: Math.round(canvas.scrollTop), previewScrolls: canvas.scrollHeight > canvas.clientHeight};
}"""


def test_the_paste_button_over_the_whole_document_shows_its_start(edit_page):
    """כפתור "הדבק" אחרי "בחר הכל" מתנהג כמו הדבקה מהמקלדת: העורך והתצוגה בתחילת המסמך החדש, והסמן שם."""
    page = edit_page
    _with_preview(page, "טקסט קיים\n" * 80)
    page.evaluate("(t) => navigator.clipboard.writeText(t)", LONG_DOC)
    page.evaluate("() => { document.querySelector('.split-preview-canvas').scrollTop = 200; }")
    page.evaluate(
        "() => { const v = window.editorManager.cmInstance;"
        " v.dispatch({selection: {anchor: 0, head: v.state.doc.length}}); }"
    )
    page.click(".btn-editor-paste")
    page.wait_for_function(
        "document.querySelector('[data-preview-canvas]').textContent.includes('פסקה 149')",
        timeout=10000,
    )
    state = page.evaluate(SCROLL_STATE)
    head = page.evaluate("() => window.editorManager.cmInstance.state.selection.main.head")
    assert state["previewScrolls"], "התנאי של הבדיקה: המסמך ארוך מהתצוגה"
    assert head == 0 and state["editorTop"] == 0 and state["previewTop"] == 0, (head, state)


def _forget_gutter_choice(page) -> None:
    """מוחק את הבחירה להסתיר את מספרי השורות (``GUTTER_STORAGE_KEY`` ב-``editor-manager.js``) — משותפת לכל הדפים בהקשר,
    כמו בחירת העורך (``_forget_editor_choice``)."""
    page.evaluate("() => localStorage.removeItem('editorGutter')")


def _forget_editor_choice(page) -> None:
    """מוחק את בחירת העורך שהחלפת עורך שמרה. ``savePreference`` ב-``editor-manager.js`` כותב אותה ל-``localStorage``,
    שמשותף לכל הדפים בהקשר של ה-fixture — ודף חדש שנפתח אחרי טסט שעבר לעורך הפשוט עלה בעורך הפשוט, בלי
    ``.cm-editor``. כל טסט שמחליף עורך קורא לזה בסיום."""
    page.evaluate("() => localStorage.removeItem('preferredEditor')")


def test_a_paste_over_the_whole_simple_editor_shows_its_start(edit_page):
    """אותו דבר בעורך הפשוט (textarea), בהדבקה אמיתית מהלוח — Ctrl+A ואז Ctrl+V. בדף נפרד באותו הקשר, כדי שהמעבר
    לעורך הפשוט לא יגיע לבדיקות אחרות בקובץ."""
    page = edit_page.context.new_page()
    try:
        page.goto(f"{ORIGIN}/edit")
        page.wait_for_selector(".cm-editor", timeout=30000)
        page.click(".btn-switch-editor")
        page.wait_for_function("window.editorManager.currentEditor === 'simple'", timeout=10000)
        page.click('[data-action="toggle-live-preview"]')
        page.wait_for_function(
            "document.querySelector('[data-preview-status]').dataset.state === 'ready'",
            timeout=30000,
        )
        page.evaluate("(t) => navigator.clipboard.writeText(t)", LONG_DOC)
        page.focus('textarea[name="code"]')
        page.keyboard.press("Control+A")
        page.keyboard.press("Control+V")
        page.wait_for_function(
            "document.querySelector('[data-preview-canvas]').textContent.includes('פסקה 149')",
            timeout=10000,
        )
        state = page.evaluate(
            """() => { const ta = document.querySelector('textarea[name="code"]');
          return {start: ta.selectionStart, end: ta.selectionEnd, top: Math.round(ta.scrollTop),
                  scrolls: ta.scrollHeight > ta.clientHeight,
                  previewTop: Math.round(document.querySelector('.split-preview-canvas').scrollTop)}; }"""
        )
        assert state["scrolls"], "התנאי של הבדיקה: הטקסט ארוך מהעורך"
        assert state["start"] == 0 and state["end"] == 0 and state["top"] == 0, state
        assert state["previewTop"] == 0, state
    finally:
        _forget_editor_choice(page)
        page.close()


def test_a_swipe_after_dragging_the_seam_does_not_resize_the_panels(edit_page):
    """בין העורך לתצוגה אין קו גרירה. עד התיקון, אחרי גרירה אחת במגע, כל החלקה בתצוגה שינתה את רוחב הפאנלים
    (``pointercancel`` במקום ``pointerup`` השאיר את מאזין התזוזה רשום). מגע אמיתי: גרירה על הגבול, ואחריה החלקה.
    """
    page = edit_page
    _with_preview(page, LONG_DOC)
    width = "() => Math.round(document.querySelector('.split-panel--editor').getBoundingClientRect().width)"
    geo = page.evaluate(
        """() => { const e = document.querySelector('.split-panel--editor').getBoundingClientRect();
      const p = document.querySelector('.split-panel--preview').getBoundingClientRect();
      const [first, second] = e.left < p.left ? [e, p] : [p, e];
      return {seam: (first.right + second.left) / 2, y: e.top + Math.min(e.height / 2, 200),
              previewX: p.left + p.width / 2}; }"""
    )
    before = page.evaluate(width)
    cdp = page.context.new_cdp_session(page)

    def touch(kind, x=0, y=0):
        points = [] if kind == "touchEnd" else [{"x": x, "y": y, "id": 1}]
        cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

    try:
        x, y = geo["seam"], geo["y"]
        touch("touchStart", x, y)
        page.wait_for_timeout(600)
        for i in range(1, 8):
            touch("touchMove", x + 15 * i, y)
        touch("touchEnd")
        x = geo["previewX"]
        touch("touchStart", x, y + 100)
        for i in range(1, 10):
            touch("touchMove", x + 4 * i, y + 100 - 30 * i)
        touch("touchEnd")
        page.wait_for_timeout(300)
        assert page.evaluate(width) == before
    finally:
        cdp.detach()


#: הכפתורים "בטל" ו"בצע שוב": המקום בשורה, המצב, אם הם מוצגים, וכיוון האייקון.
HISTORY_BUTTONS = """() => {
  const group = document.querySelector('.editor-clipboard-actions');
  const undo = group.querySelector('.btn-editor-undo');
  const redo = group.querySelector('.btn-editor-redo');
  const buttons = [...group.querySelectorAll('button')];
  return {
    first: buttons.indexOf(undo) === 0 && buttons.indexOf(redo) === 1,
    shown: [undo, redo].map((b) => getComputedStyle(b).display !== 'none'),
    disabled: [undo.disabled, redo.disabled],
    icon: getComputedStyle(undo.querySelector('i')).transform,
  };
}"""


def test_undo_and_redo_on_the_edit_page_and_none_in_the_simple_editor(edit_page):
    """בעמוד העריכה הכפתורים עובדים על ההיסטוריה של CodeMirror, כמו בעורך הציבורי, והחץ בתמונת ראי גם כאן — השורה
    מימין לשמאל, גם כשהעורך עצמו משמאל לימין. **בעורך הפשוט הם מוסתרים:** ה"בטל" של הדפדפן הוא מחסנית אחת לכל
    העמוד, ונמדד שהוא ביטל הקלדה בשדה שם הקובץ במקום בעורך (ההסבר ב-``runHistoryCommand`` ב-``editor-manager.js``).
    בחזרה לעורך המתקדם הם שוב מוצגים, ומושבתים — לעורך החדש עוד אין היסטוריה. בדף נפרד באותו הקשר, כדי שהמעבר
    לעורך הפשוט לא יגיע לבדיקות אחרות בקובץ."""
    page = edit_page.context.new_page()
    try:
        page.goto(f"{ORIGIN}/edit")
        page.wait_for_selector(".cm-editor", timeout=30000)
        state = page.evaluate(HISTORY_BUTTONS)
        assert state == {
            "first": True,
            "shown": [True, True],
            "disabled": [True, True],
            "icon": "matrix(-1, 0, 0, 1, 0, 0)",
        }, state

        text = "() => window.editorManager.cmInstance.state.doc.toString()"
        before = page.evaluate(text)
        page.evaluate(
            "() => { const v = window.editorManager.cmInstance;"
            " v.dispatch({changes: {from: v.state.doc.length, insert: '\\nנוסף'}}); }"
        )
        assert page.evaluate(HISTORY_BUTTONS)["disabled"] == [False, True]
        page.click(".btn-editor-undo")
        assert page.evaluate(text) == before
        assert page.evaluate(HISTORY_BUTTONS)["disabled"] == [True, False]
        page.click(".btn-editor-redo")
        assert page.evaluate(text) == before + "\nנוסף"

        page.click(".btn-switch-editor")
        page.wait_for_function("window.editorManager.currentEditor === 'simple'", timeout=10000)
        assert page.evaluate(HISTORY_BUTTONS)["shown"] == [False, False]
        # התווית של העורך הפשוט נשארה; רק "קיצורי מקלדת זמינים" של העורך המתקדם הוסרה
        label = (
            "() => { const l = document.querySelector('.editor-info-primary');"
            " return l.hidden ? null : l.textContent.trim(); }"
        )
        assert page.evaluate(label) == "עורך טקסט בסיסי"

        page.click(".btn-switch-editor")
        page.wait_for_function(
            "window.editorManager.currentEditor === 'codemirror' && !!window.editorManager.cmInstance",
            timeout=30000,
        )
        state = page.evaluate(HISTORY_BUTTONS)
        assert state["shown"] == [True, True] and state["disabled"] == [True, True], state
        assert page.evaluate(label) is None
    finally:
        _forget_editor_choice(page)
        page.close()


# ---------------------------------------------------------------------------
# סבב חמישי (נובמבר 2026): שורת הכפתורים בטלפון, התווית "קוד", והלשוניות "עורך" / "תצוגה חיה".
# ---------------------------------------------------------------------------

#: הכפתורים "הדבק" ו-MD, והשורה: באיזה גובה כל אחד, ומה הרוחב שלו מול רוחב השורה.
PASTE_AND_MD = """() => {
  const box = (s) => document.querySelector(s).getBoundingClientRect();
  const paste = box('.btn-editor-paste'), md = box('.md-toolbar-trigger'), copy = box('.btn-editor-copy');
  const row = box('.editor-switcher-row');
  const label = document.querySelector('label[for="codeTextarea"]');
  const l = label.getBoundingClientRect();
  return {
    pasteMiddle: Math.round(paste.top + paste.height / 2), mdMiddle: Math.round(md.top + md.height / 2),
    copyMiddle: Math.round(copy.top + copy.height / 2),
    pasteWidth: paste.width, rowWidth: row.width,
    clipHeights: [...new Set([...document.querySelectorAll('.btn-editor-clip')].filter((b) => b.offsetParent)
      .map((b) => b.getBoundingClientRect().height))],
    labelSize: [l.width, l.height],
    labelOf: document.getElementById('codeTextarea').labels[0].textContent.trim(),
  };
}"""


def _phone_page(edit_page, width=390):
    page = edit_page.context.new_page()
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{ORIGIN}/edit")
    page.wait_for_selector(".cm-editor", timeout=30000)
    return page


def test_on_a_phone_paste_is_as_wide_as_its_text_and_md_sits_beside_it(edit_page):
    """בטלפון "הדבק" ברוחב הטקסט שלו, וכפתור ה-MD באותה שורה איתו, בקצה. עד נובמבר 2026 הכפתורים התרחבו למלא את
    השורה: "הדבק", שירד לשורה שנייה לבד, תפס את כולה, ו-MD ירד לשורה שלישית (צילום המסך של המשתמש). וברוחב שבו
    "הדבק" נכנס לשורה הראשונה, MD ירד לשורה משלו (נמדד ב-390 וב-430). "הדבק", ההודעות ו-MD הם עכשיו יחידה אחת
    שלא נשברת (``.editor-clip-tail``). כל הכפתורים באותו גובה, גם ברוחב של מחשב, כשכולם ו-MD בשורה אחת: MD גבוה
    מהם בקצת, והוא לא מותח אותם (``.editor-clip-head``). ובאותו דף: התווית "קוד" שמעל העורך מוסתרת מהעין ונשארת
    לקורא מסך."""
    for width in (360, 390, 430, 1000):
        page = _phone_page(edit_page, width)
        try:
            state = page.evaluate(PASTE_AND_MD)
            assert state["pasteMiddle"] == state["mdMiddle"], (width, state)
            assert len(state["clipHeights"]) == 1, (width, state)
            # בטלפון "הדבק" ו-MD בשורה השנייה; במחשב הכול בשורה אחת
            assert (state["pasteMiddle"] > state["copyMiddle"]) == (width < 768), (width, state)
            assert state["pasteWidth"] < state["rowWidth"] / 3, (width, state)
            assert page.evaluate(MD_AT_ROW_END), width
            assert state["labelSize"] == [1, 1], (width, state)
            assert state["labelOf"] == "קוד", (width, state)
        finally:
            page.close()


#: ערכות מיובאות לדוגמה — המשתנים שהמפרסר מייצר, על ``:root`` (כמו הבלוק ``user-custom-theme`` של ``base.html``).
LIGHT_IMPORTED = (
    "--bg-primary:#f5efe6;--bg-secondary:#efe6d8;--bg-tertiary:#e8dcc8;--text-primary:#3b2f2a;"
    "--text-secondary:#6b5a50;--primary:#8a5a44;--glass:rgba(0,0,0,.04);--glass-border:rgba(0,0,0,.12)"
)
DARK_IMPORTED = (
    "--bg-primary:#1e1e1e;--bg-secondary:#252526;--bg-tertiary:#2d2d30;--text-primary:#d4d4d4;"
    "--text-secondary:#a0a0a0;--primary:#569cd6;--glass:rgba(255,255,255,.04);--glass-border:rgba(255,255,255,.12)"
)
TAB_THEMES = [
    ("classic", None),
    ("dark", None),
    ("forest", None),
    ("rose-pine-dawn", None),
    ("high-contrast", None),
    ("custom", LIGHT_IMPORTED),
    ("custom", DARK_IMPORTED),
]

TABS = """() => {
  const list = document.querySelector('.split-tabs');
  return [...list.querySelectorAll('[role=tab]')].map((t) => {
    const s = getComputedStyle(t);
    return {text: t.textContent.trim(), shown: !!t.offsetParent, selected: t.getAttribute('aria-selected') === 'true',
            color: s.color, listColor: getComputedStyle(list).color, opacity: s.opacity, weight: s.fontWeight,
            shadow: s.boxShadow, border: parseFloat(s.borderBottomWidth) || 0};
  });
}"""


def _rgb(css: str) -> tuple[float, float, float]:
    import re

    nums = [float(v) for v in re.findall(r"[\d.]+", css)]
    return tuple(nums[:3])


def _contrast(a, b) -> float:
    def lum(c):
        def f(v):
            v /= 255
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

        return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _tab_pixels(page, border: float):
    """הרקע של הלשונית הנבחרת והקו שבתחתיתה, כפי שהם בצילום: חציון של שורת פיקסלים ליד הקצה העליון (מעל הטקסט),
    ושל שורה בתוך שלושת הפיקסלים התחתונים שמעל המסגרת — הקו (``box-shadow`` פנימי) מצויר בתוך המסגרת, ובניגודיות
    גבוהה יש לכפתור מסגרת לבנה. לא מחשבים את הרקע מה-CSS: בערכה Classic יש מאחורי הלשוניות מעבר צבעים, ושכבות
    שקופות מעליו."""
    import io
    import statistics

    from PIL import Image

    shot = Image.open(
        io.BytesIO(page.locator('.split-tabs [aria-selected="true"]').screenshot())
    ).convert("RGB")
    w, h = shot.size
    dpr = 2  # ה-``device_scale_factor`` של ההקשר ב-``edit_page``

    def row(y):
        px = [shot.getpixel((x, y)) for x in range(8 * dpr, w - 8 * dpr)]
        return tuple(statistics.median(p[i] for p in px) for i in range(3))

    return row(round((border + 3) * dpr)), row(round(h - (border + 1.5) * dpr))


def test_on_a_phone_the_tabs_come_with_the_preview_and_the_selected_one_stands_out_in_every_theme(
    edit_page,
):
    """הלשוניות מופיעות רק כשהתצוגה החיה דלוקה, והשנייה נקראת "תצוגה חיה". הנבחרת מסומנת בכל ערכה, גם מיובאת:
    הטקסט בצבע של שורת הכלים, מודגש, וקו תחתון באותו צבע — ולכן הקו נראה בכל מקום שבו הטקסט נקרא. הלא נבחרת באותו
    צבע, בלי קו ובלי דהייה. **הבאג:** הנבחרת קיבלה את צבע הטקסט של התצוגה החיה, כמעט לבן, ובערכה בהירה היא כמעט
    נעלמה — ניגודיות 1.42 ב-Rose Pine Dawn (נמדד); ובניגודיות גבוהה שתי הלשוניות נראו אותו דבר. הלשוניות גם הוצגו
    כשהתצוגה כבויה, ו"תצוגה חיה" פתחה פאנל ריק."""
    page = _phone_page(edit_page)
    try:
        _set_preview(page, False)
        assert [t["shown"] for t in page.evaluate(TABS)] == [False, False]
        _set_preview(page, True)
        tabs = page.evaluate(TABS)
        assert [t["text"] for t in tabs] == ["עורך", "תצוגה חיה"], tabs
        assert [t["shown"] for t in tabs] == [True, True], tabs

        for theme, variables in TAB_THEMES:
            page.evaluate(
                """([t, v]) => { const r = document.documentElement; r.setAttribute('data-theme', t);
                  if (t === 'custom') r.setAttribute('data-theme-type', 'custom');
                  else r.removeAttribute('data-theme-type');
                  r.style.cssText = v || ''; }""",
                [theme, variables],
            )
            page.wait_for_timeout(250)  # ה-``transition`` של הרקע
            selected, other = page.evaluate(TABS)
            name = (
                theme
                if variables is None
                else ("imported-light" if variables == LIGHT_IMPORTED else "imported-dark")
            )
            assert selected["selected"] and not other["selected"], name
            assert (selected["weight"], other["weight"]) == ("700", "400"), (name, selected, other)
            assert "inset" in selected["shadow"] and selected["shadow"].startswith(
                selected["color"]
            ), (name, selected)
            assert other["shadow"] == "none" and other["opacity"] == "1", (name, other)
            bg, line = _tab_pixels(page, selected["border"])
            assert _contrast(line, bg) >= 3, (name, bg, line)
            if theme == "high-contrast":
                # הפוכה: לבן, ושחור עליו (``--split-tabs-selected-*`` של הערכה)
                assert bg == (255, 255, 255) and _rgb(selected["color"]) == (0, 0, 0), (
                    name,
                    bg,
                    selected,
                )
            else:
                assert selected["color"] == selected["listColor"] == other["color"], (
                    name,
                    selected,
                    other,
                )
            if theme == "rose-pine-dawn":
                assert _contrast(_rgb(selected["color"]), bg) >= 4.5, (name, bg, selected)
    finally:
        page.close()


# --- גלילה מסונכרנת בין העורך לתצוגה (``live-preview-scroll-sync.js``) -----------------------------------------
# בעמוד העריכה יש מספרי שורות, בשונה מהעורך הציבורי (``tests/test_markdown_editor_browser.py``,
# שם רוב הבדיקות של הסנכרון). המדידה ב-``tests/_scroll_sync_harness.py``.

#: מסמך שבו היחס בין הגובה בעורך לגובה בתצוגה משתנה לאורכו: בחצי הראשון טבלאות — שורה קצרה בעורך, ושורה עם ריפוד
#: וגבול בתצוגה — ובחצי השני בלוקי קוד, שבהם שורה בעורך היא בערך שורה בתצוגה. לכן גלילה לפי אחוזים הייתה מראה
#: באמצע המסמך חלק אחר.
SYNC_DOC = "\n\n".join(
    [f"## חלק {i}\n\n| א | ב |\n|---|---|\n" + "\n".join(f"| {j} | {j * 2} |" for j in range(8)) for i in range(7)]
    + [f"## חלק {i}\n\n```python\n" + "\n".join(f"x{j} = {j}" for j in range(16)) + "\n```" for i in range(7, 14)]
) + "\n"


def test_on_the_edit_page_the_preview_follows_the_editor_line_by_line(edit_page):
    page = edit_page
    _with_preview(page, SYNC_DOC)
    # ``_with_preview`` מחכה ל"מעודכנת", שיכולה להיות עוד של הטקסט הקודם: CodeMirror מעביר את הטקסט ל-textarea באיחור.
    page.wait_for_function(
        "document.querySelector('[data-preview-canvas]').textContent.includes('חלק 13')", timeout=30000
    )
    sync.install(page)
    lines = sync.headings(page)
    assert len(lines) == 14, lines
    sync.lead(page, ".cm-scroller")
    results = {}
    for line in lines[1::2]:
        sync.place_editor(page, line)
        results[line] = sync.state(page, line)
    off = {line: round(r["previewDelta"], 1) for line, r in results.items() if abs(r["previewDelta"]) > 3}
    assert off == {}, off
    # התנאי של הבדיקה: גלילה לפי אחוזים הייתה מראה כאן חלק אחר (נמדד: עד 146px, מול 1.2px של הסנכרון).
    assert max(abs(r["proportionalDelta"]) for r in results.values()) > 30, results


def test_the_simple_editor_has_no_synced_scrolling(edit_page):
    """בעורך הפשוט (textarea) אין סנכרון — החלטת המשתמש, נובמבר 2026: גלילה בעורך לא מזיזה את התצוגה, וגלילה
    בתצוגה לא מזיזה את העורך. בדף נפרד באותו הקשר, כדי שהמעבר לעורך הפשוט לא יגיע לבדיקות אחרות בקובץ."""
    page = edit_page.context.new_page()
    try:
        page.goto(f"{ORIGIN}/edit")
        page.wait_for_selector(".cm-editor", timeout=30000)
        page.click(".btn-switch-editor")
        page.wait_for_function("window.editorManager.currentEditor === 'simple'", timeout=10000)
        page.evaluate(
            "(t) => { const ta = document.querySelector('textarea[name=\"code\"]'); ta.value = t;"
            " ta.dispatchEvent(new Event('input', {bubbles: true})); }",
            SYNC_DOC,
        )
        page.click('[data-action="toggle-live-preview"]')
        page.wait_for_function(
            "document.querySelector('[data-preview-canvas]').textContent.includes('חלק 13')", timeout=30000
        )
        tops = """() => ({editor: document.querySelector('textarea[name="code"]').scrollTop,
                        preview: document.querySelector('[data-preview-canvas]').scrollTop})"""

        sync.lead(page, 'textarea[name="code"]')
        page.evaluate("() => { document.querySelector('textarea[name=\"code\"]').scrollTop = 600; }")
        sync.settle(page, 500)
        s = page.evaluate(tops)
        assert s["editor"] > 0 and s["preview"] == 0, s

        sync.lead(page, ".split-preview-canvas")
        page.evaluate("() => { document.querySelector('[data-preview-canvas]').scrollTop = 900; }")
        sync.settle(page, 500)
        after = page.evaluate(tops)
        assert after["preview"] > 0 and after["editor"] == s["editor"], (s, after)
    finally:
        _forget_editor_choice(page)
        page.close()


#: מה שמתחת לתצוגה החיה: שורת המידע (שפה, גודל, זמן) והסטטוס — האם הם מוצגים, ומה כתוב בהם.
PREVIEW_FOOTER = """() => {
  const shown = (el) => getComputedStyle(el).display !== 'none' && el.getBoundingClientRect().height > 0;
  const meta = document.querySelector('[data-preview-meta]');
  const status = document.querySelector('[data-preview-status]');
  return {metaShown: shown(meta), metaText: meta.textContent.trim(), statusShown: shown(status),
          state: status.dataset.state, statusText: status.textContent.trim()};
}"""


def test_under_the_preview_only_an_error_is_shown(edit_page):
    """מתחת לתצוגה החיה בעמוד העריכה אין שורת מידע (``markdown • 8.6 KB • 207ms``) ואין "התצוגה מעודכנת." — כמו בעורך
    הציבורי, מאותו כלל ב-``split-view.css``. כשהרינדור נכשל ההודעה כן מוצגת: התצוגה ממשיכה להציג את הרינדור הקודם, ובלי
    ההודעה הוא היה נראה תקין. השגיאה נגרמת בדף נפרד שבו ספריית ה-Markdown לא נטענת: הבקר פונה ל-``/api/preview/live``,
    והפנייה נכשלת."""
    page = edit_page
    _with_preview(page, "# כותרת\n\nפסקה-לבדיקת-השורה\n")
    page.wait_for_function(
        "document.querySelector('[data-preview-canvas]').textContent.includes('פסקה-לבדיקת-השורה')", timeout=30000
    )
    s = page.evaluate(PREVIEW_FOOTER)
    assert s["state"] == "ready" and s["metaText"].startswith("markdown"), "התנאי של הבדיקה: השורה מתעדכנת, רק מוסתרת"
    assert not s["metaShown"] and not s["statusShown"], s

    broken = edit_page.context.new_page()
    try:
        # לפי הנתיב ולא בגלוב: הקובץ נטען עם ``?v=...``, וגלוב בלי ה-query לא תופס אותו.
        broken.route(lambda url: urlsplit(url).path.endswith("/md_preview.bundle.js"), lambda route: route.abort())
        broken.goto(f"{ORIGIN}/edit")
        broken.wait_for_selector(".cm-editor", timeout=30000)
        broken.click('[data-action="toggle-live-preview"]')
        broken.wait_for_function(
            "document.querySelector('[data-preview-status]').dataset.state === 'error'", timeout=30000
        )
        s = broken.evaluate(PREVIEW_FOOTER)
        assert s["statusShown"] and s["statusText"], s
        assert not s["metaShown"], s
    finally:
        broken.close()


# ---------------------------------------------------------------------------
# סבב שישי (27.12.2026): מספרי השורות באמצע הפס, הכפתור שמסתיר אותו, מגירת ההתראות והשוליים.
# ---------------------------------------------------------------------------

#: המרחק הגדול ביותר של מרכז המספר מאמצע הפס, לכל מספר ספרות; והמרחק הקטן ביותר בין מספר לחץ הקיפול שלידו.
NUMBERS_IN_THE_STRIP = """() => {
  const strip = document.querySelector('.cm-gutters').getBoundingClientRect();
  const fold = document.querySelector('.cm-foldGutter').getBoundingClientRect();
  const off = {};
  let gap = Infinity;
  for (const cell of document.querySelectorAll('.cm-lineNumbers .cm-gutterElement')) {
    if (!cell.offsetHeight || !cell.firstChild || getComputedStyle(cell).visibility === 'hidden') continue;
    const range = document.createRange();
    range.selectNodeContents(cell);
    const n = range.getBoundingClientRect(), digits = cell.textContent.length;
    off[digits] = Math.max(off[digits] || 0, Math.abs((n.left + n.right) / 2 - (strip.left + strip.right) / 2));
    gap = Math.min(gap, Math.max(fold.left - n.right, n.left - fold.right));
  }
  return {off, gap};
}"""


def _set_text(page, text):
    page.evaluate(
        "(t) => { const v = window.editorManager.cmInstance;"
        " v.dispatch({changes: {from: 0, to: v.state.doc.length, insert: t}}); }",
        text,
    )


def test_the_line_numbers_stand_in_the_middle_of_the_strip(edit_page):
    """מאמצע הפס כולו, כולל עמודת החצים, בספרה אחת, בשתיים ובשלוש. לפני התיקון המספר היה 16.5px מהאמצע בספרה אחת ו-11.6
    בשתיים. והמספר לא נוגע בחץ, גם בשלוש ספרות."""
    with _opened(edit_page, "/edit") as page:
        _set_text(page, "\n".join(f"שורה {i}" for i in range(1, 160)))
        page.wait_for_timeout(150)
        # CodeMirror מצייר גם שורות שמתחת לחלון, ולכן שלוש הספרות כבר בעמודה
        strip = page.evaluate(NUMBERS_IN_THE_STRIP)
        assert set(strip["off"]) == {"1", "2", "3"}, strip
        assert max(strip["off"].values()) < 0.5 and strip["gap"] >= 0, strip


#: הפס, הכפתור שמעליו, ומה שהסתרה שלו אסור לה לשנות. ``line`` — השורה שמצוירת בראש העורך, ואיפה היא מתחילה. היא נמדדת
#: מה-DOM ולא מ-CodeMirror: בלי ``requestMeasure`` הוא ממשיך לענות לפי הגבהים שלפני ההסתרה.
GUTTER = """() => {
  const v = window.editorManager.cmInstance, btn = document.querySelector('.btn-editor-gutter');
  const strip = document.querySelector('.cm-gutters'), a = document.activeElement;
  const top = v.scrollDOM.getBoundingClientRect().top;
  const line = [...document.querySelectorAll('.cm-line')].find((e) => e.getBoundingClientRect().bottom > top + 3);
  return {
    strip: strip.offsetWidth > 0, button: btn.offsetWidth > 0,
    pressed: btn.getAttribute('aria-pressed'), title: btn.title, name: btn.getAttribute('aria-label'),
    kept: {
      line: line && [v.state.doc.lineAt(v.posAtDOM(line)).number, Math.round(line.getBoundingClientRect().top - top)],
      folded: document.querySelectorAll('.cm-foldPlaceholder').length,
      undo: window.CodeMirror6.undoDepth(v.state), text: v.state.doc.length,
      focus: a === document.body ? 'body' : a.className,
    },
  };
}"""
SHOWN = {"strip": True, "button": True, "pressed": "true", "title": "הסתר מספרי שורות", "name": "מספרי שורות"}
HIDDEN = {"strip": False, "button": True, "pressed": "false", "title": "הצג מספרי שורות", "name": "מספרי שורות"}


def _gutter(page):
    state = page.evaluate(GUTTER)
    return state.pop("kept"), state


def _assert_kept(page, before, shown):
    """הכול כמו ``before``, והשורה שבראש העורך באותו מקום עד כדי עיגול: המיקום שלה על המסך אינו מספר שלם."""
    after, state = _gutter(page)
    assert state == shown
    assert {**after, "line": after["line"][0]} == {**before, "line": before["line"][0]}, (before, after)
    assert abs(after["line"][1] - before["line"][1]) <= 1, (before, after)


def test_the_gutter_button_hides_the_strip_and_brings_it_back(edit_page):
    """הסתרה והצגה לא מאבדות כלום: קטע מקופל נשאר מקופל, "בטל" נשמר, השורה שבראש העורך נשארת במקומה — במסמך עם שורות
    ארוכות באמצע גלילה, שבו הרוחב שהשתנה משנה את הגובה של כל שורה — והפוקוס לא זז."""
    # באורכים שונים: חלק מהשורות נשברות אחרת כשהרוחב משתנה, ורק אז יש מה שיזוז
    paragraphs = ["מילים שנשברות לכמה שורות " * (12 + i % 5) + str(i) for i in range(60)]
    with _opened(edit_page, "/edit", size=(1482, 926)) as page:
        try:
            _set_text(page, "# כותרת\n\n" + "\n\n".join(f"## סעיף {i}\n\n{text}" for i, text in enumerate(paragraphs)))
            page.wait_for_timeout(200)
            page.evaluate(
                """() => {
              const v = window.editorManager.cmInstance, line = v.state.doc.line(63);
              v.scrollDOM.scrollTop = v.lineBlockAt(line.from).top;
            }"""
            )
            page.wait_for_timeout(200)
            # קיפול כמו משתמש: לחיצה על החץ של הכותרת השנייה שעל המסך
            page.evaluate(
                """() => { const box = document.querySelector('.cm-scroller').getBoundingClientRect();
              const arrows = [...document.querySelectorAll('.cm-foldGutter .cm-gutterElement span')]
                .filter((e) => { const r = e.getBoundingClientRect(); return r.top > box.top + 80 && r.bottom < box.bottom; });
              arrows[0].click(); }"""
            )
            page.wait_for_timeout(200)
            before, state = _gutter(page)
            assert state == SHOWN and before["folded"] == 1 and before["line"][0] > 50 and before["undo"] == 1, (before, state)

            page.tap(".btn-editor-gutter")
            page.wait_for_timeout(200)
            _assert_kept(page, before, HIDDEN)
            page.tap(".btn-editor-gutter")
            page.wait_for_timeout(400)
            _assert_kept(page, before, SHOWN)
        finally:
            _forget_gutter_choice(page)


#: אוסף, מהרגע הראשון של העמוד, אם הפס צויר — בכל פריים ובכל שינוי ב-DOM.
WATCH_THE_STRIP = """
window.__strip = new Set();
const look = () => { const g = document.querySelector('.cm-gutters'); if (g) window.__strip.add(getComputedStyle(g).display); };
new MutationObserver(look).observe(document, {childList: true, subtree: true});
(function frame() { look(); requestAnimationFrame(frame); })();
"""


def test_the_gutter_choice_is_kept_for_every_document_and_only_for_markdown(edit_page):
    """הבחירה נשמרת במכשיר: מסמך Markdown אחר נפתח בלי הפס, והוא לא מהבהב בטעינה. קובץ קוד מציג אותו, בלי הכפתור — גם
    כשהשפה מתחלפת באמצע העבודה."""
    with _opened(edit_page, "/edit") as page:
        page.click(".btn-editor-gutter")
        assert _gutter(page)[1] == HIDDEN
        # רק הבחירה עוברת הלאה: טיוטה שטסט אחר השאיר הייתה פותחת את עמוד ההעלאה עם שם של קובץ Markdown
        page.evaluate("() => { const kept = localStorage.getItem('editorGutter'); localStorage.clear(); localStorage.setItem('editorGutter', kept); }")
    try:
        with _opened(edit_page, "/upload-page", init=WATCH_THE_STRIP) as page:
            assert _gutter(page)[1] == {**HIDDEN, "strip": True, "button": False}, "עמוד ההעלאה נפתח בלי שפה"
            _switch_by_name(page, "markdown")
            page.wait_for_timeout(200)
            assert _gutter(page)[1] == HIDDEN
        with _opened(edit_page, "/edit", init=WATCH_THE_STRIP) as page:
            page.wait_for_timeout(300)
            assert page.evaluate("() => [...window.__strip]") == ["none"], "הפס הבהב בטעינה"
            assert _gutter(page)[1] == HIDDEN
            _switch_by_select(page, "code")
            page.wait_for_timeout(200)
            assert _gutter(page)[1] == {**HIDDEN, "strip": True, "button": False}
            _switch_by_select(page, "markdown")
            page.wait_for_timeout(200)
            assert _gutter(page)[1] == HIDDEN
            # בעורך הפשוט אין פס, ולכן אין גם כפתור
            page.click(".btn-switch-editor")
            page.wait_for_function("window.editorManager.currentEditor === 'simple'", timeout=10000)
            assert page.evaluate("() => document.querySelector('.btn-editor-gutter').hidden")
            _forget_editor_choice(page)
    finally:
        _forget_gutter_choice(edit_page)


@pytest.mark.parametrize(
    "start,to,state",
    [
        ("/edit", "python", {"strip": True, "button": False}),
        ("/edit-code", "markdown", {"strip": False, "button": True}),
    ],
    ids=["to-code", "to-markdown"],
)
def test_the_strip_and_its_button_change_together_when_the_language_is_slow(edit_page, start, to, state):
    """כשהעורך נטען מה-CDN, התמיכה בשפה מגיעה מהרשת, ולפעמים לא מגיעה בכלל. הפס לא מחכה לה: אחרת מעבר מ-Markdown לקוד היה
    מסתיר את הכפתור ומשאיר את הפס מוסתר, בלי דרך להחזיר אותו. התמיכה בשפה כאן לא מגיעה לעולם."""
    with _opened(edit_page, start, init="localStorage.setItem('editorGutter', 'hidden');") as page:
        try:
            page.evaluate("() => { window.editorManager.getLanguageSupport = () => new Promise(() => {}); }")
            page.select_option("#languageSelect", to)
            page.wait_for_timeout(200)
            now = _gutter(page)[1]
            assert {key: now[key] for key in state} == state, now
        finally:
            _forget_gutter_choice(page)


def test_the_gutter_button_stands_over_the_strip_in_line_with_the_last_row(edit_page):
    """הכפתור מעל הפס, מימין לכל הכפתורים, על הקו של "הדבק" ובגובה שלו — כשהכול בשורה אחת, כש"עורך פשוט" בשורה משלו,
    ובטלפון."""
    for size, preview in (((1482, 926), False), ((1000, 700), True), ((820, 1000), False), ((412, 860), False), ((360, 760), False)):
        with _opened(edit_page, "/edit", size=size) as page:
            _set_preview(page, preview)
            s = page.evaluate(
                """() => {
              const box = (q) => { const r = document.querySelector(q).getBoundingClientRect(); return {left: r.left, right: r.right, top: r.top, height: r.height}; };
              const others = [...document.querySelectorAll('.editor-switcher button')].filter((b) => b.offsetParent && !b.matches('.btn-editor-gutter, .md-toolbar-dropdown *'));
              return {btn: box('.btn-editor-gutter'), strip: box('.cm-gutters'), paste: box('.btn-editor-paste'),
                      others: Math.max(...others.map((b) => b.getBoundingClientRect().right))};
            }"""
            )
            assert s["btn"]["left"] >= s["others"], (size, s)
            middle = (s["btn"]["left"] + s["btn"]["right"]) / 2
            assert s["strip"]["left"] < middle < s["strip"]["right"], (size, s)
            assert abs(s["btn"]["top"] - s["paste"]["top"]) < 1 and abs(s["btn"]["height"] - s["paste"]["height"]) < 0.5, (size, s)


#: דוגם פריימים אחרי לחיצה: כמה הפס מוזז מהמקום שלו, ורוחב הטקסט.
SAMPLE_THE_STRIP = """() => new Promise((done) => {
  const out = [], start = performance.now();
  document.querySelector('.btn-editor-gutter').click();
  (function frame() {
    const g = document.querySelector('.cm-gutters'), t = getComputedStyle(g).transform;
    out.push([t === 'none' ? 0 : new DOMMatrixReadOnly(t).m41, Math.round(document.querySelector('.cm-content').getBoundingClientRect().width)]);
    if (performance.now() - start < 400) requestAnimationFrame(frame); else done(out);
  })();
})"""


@pytest.mark.parametrize("theme", ["classic", "dark"])
def test_the_strip_slides_in_from_the_right_and_leaves_at_once(edit_page, theme):
    """בהצגה הפס נכנס מימין ונוחת במקומו, והטקסט זז פעם אחת; בהסתרה הוא נעלם מיד. גם בערכה כהה, ששם ``dark-mode.css``
    דורס ``transition`` של מחלקה."""
    with _opened(edit_page, "/edit") as page:
        try:
            page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", theme)
            hide = page.evaluate(SAMPLE_THE_STRIP)
            assert {x for x, _ in hide} == {0}, hide
            show = page.evaluate(SAMPLE_THE_STRIP)
            assert show[0][0] > 10 and show[-1][0] == 0, show
            assert len({width for _, width in show[1:]}) == 1, show
            page.emulate_media(reduced_motion="reduce")
            page.evaluate(SAMPLE_THE_STRIP)
            assert {x for x, _ in page.evaluate(SAMPLE_THE_STRIP)} == {0}
        finally:
            _forget_gutter_choice(page)


#: תפריט ה-MD והמגירה שבתוכו. ``covers`` — המגירה על כל שטח התפריט, עד הגבול שלו.
SHEET = """() => {
  const menu = document.querySelector('.md-toolbar-dropdown'), sheet = document.querySelector('.md-toolbar-sheet');
  const m = menu.getBoundingClientRect(), s = sheet.getBoundingClientRect();
  const button = document.querySelector('[data-md-action="open-sheet"]');
  return {
    menu: getComputedStyle(menu).visibility === 'visible' && menu.classList.contains('is-open'),
    open: sheet.classList.contains('is-open'), expanded: button.getAttribute('aria-expanded'),
    covers: Math.abs(s.top - m.top - menu.clientTop) < 0.6 && Math.abs(s.height - menu.clientHeight) < 0.6 && Math.abs(s.width - menu.clientWidth) < 0.6,
    offset: s.top - m.top - menu.clientTop, menuHeight: menu.clientHeight,
    inert: [sheet.inert, [...menu.children].filter((e) => e !== sheet).every((e) => e.inert)],
    onScreen: m.top >= 0 && m.left >= 0 && m.right <= innerWidth && m.bottom <= innerHeight,
    menuScroll: menu.scrollTop, overflow: getComputedStyle(menu).overflow, still: sheet.getAnimations().length === 0,
    focus: document.activeElement.textContent.trim().split(/\\s+/).pop(),
  };
}"""


def _touch(page, selector):
    """נגיעה במרכז האלמנט, בלי ``page.tap``: על אלמנט שזז הוא מנסה שוב, ובדרך גולל את העמוד בעצמו — ואז אי אפשר לדעת מי
    הזיז את התפריט."""
    page.touchscreen.tap(
        *page.evaluate(
            "(s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }",
            selector,
        )
    )


def _open_the_menu(page):
    page.evaluate("() => { document.querySelector('.editor-switcher').scrollIntoView({block: 'start'}); document.body.scrollTop -= 90; }")
    _touch(page, ".md-toolbar-trigger")
    poll(
        page,
        f"() => {{ const s = ({SHEET})(); return s.menu && !document.querySelector('.md-toolbar-dropdown').getAnimations().length ? true : s; }}",
        "תפריט ה-MD נפתח",
    )


def _sheet(page, opened: bool):
    """המצב מתחלף מיד; ``still`` — התנועה נגמרה, והמיקום הוא הסופי."""
    return poll(
        page,
        f"(open) => {{ const s = ({SHEET})(); return {{...s, ok: s.open === open && s.still}}; }}",
        "המגירה במקומה",
        opened,
    )


def _open_the_sheet(page):
    _touch(page, '[data-md-action="open-sheet"]')
    return _sheet(page, True)


@pytest.mark.parametrize("size", [(1482, 926), (820, 1100), (412, 860), (360, 760)], ids=lambda s: str(s[0]))
def test_the_alerts_drawer_covers_the_md_menu_and_stays_on_the_screen(edit_page, size):
    """המגירה בגודל התפריט בדיוק, והתפריט כולו על המסך — גם בטלפון, ששם הוא היה ``fixed`` שנצמד לכרטיס ונגמר מתחת למסך.
    מה שמוסתר הוא ``inert``: Tab לא נכנס למגירה סגורה, ולא לפריטים שמתחת למגירה פתוחה."""
    with _opened(edit_page, "/edit", size=size) as page:
        _open_the_menu(page)
        closed = page.evaluate(SHEET)
        assert closed["onScreen"] and closed["inert"] == [True, False] and closed["expanded"] == "false", closed
        # מגירה סגורה יושבת מתחת לתפריט, והוא חותך אותה. ``clip`` ולא ``hidden``, שהיה הופך את התפריט לקופסת גלילה
        assert closed["offset"] >= closed["menuHeight"] - 0.6 and closed["overflow"] == "clip", closed

        opened = _open_the_sheet(page)
        assert opened["covers"] and opened["onScreen"] and opened["inert"] == [False, True], opened
        assert opened["expanded"] == "true" and opened["focus"] == "הערה", opened
        for _ in range(5):  # הפוקוס עובר בין השורות, והתפריט עצמו לא נגלל
            page.keyboard.press("Tab")
        assert page.evaluate("() => !!document.activeElement.closest('.md-sheet-list')")
        assert page.evaluate(SHEET)["menuScroll"] == 0

        _touch(page, '[data-md-action="close-sheet"]')
        back = _sheet(page, False)
        assert back["menu"] and back["inert"] == [True, False] and back["focus"] == "התראות", back


def test_escape_leaves_the_drawer_first_and_the_menu_second(edit_page):
    with _opened(edit_page, "/edit") as page:
        _open_the_menu(page)
        _open_the_sheet(page)
        page.keyboard.press("Escape")
        assert _sheet(page, False)["menu"], "Escape ראשון מחזיר לתפריט"
        page.keyboard.press("Escape")
        assert not page.evaluate(SHEET)["menu"], "Escape שני סוגר אותו"

        # נסגר מתוך המגירה (נגיעה מחוץ לתפריט) — הפתיחה הבאה מתחילה מהתפריט
        _open_the_menu(page)
        _open_the_sheet(page)
        page.tap(".split-toolbar-hint")
        assert not page.evaluate(SHEET)["menu"]
        _open_the_menu(page)
        assert not page.evaluate(SHEET)["open"]


def _drag_the_handle(page, distance, *, steps=6):
    """גרירה אמיתית באצבע, עם הידית מתחת לאצבע לכל אורכה. מחזיר כמה המגירה ירדה בסוף הגרירה, לפני העזיבה."""
    cdp = page.context.new_cdp_session(page)
    x, y = page.evaluate(
        "() => { const r = document.querySelector('.md-sheet-grab').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }"
    )
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    for i in range(1, steps + 1):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y + distance * i / steps}]})
        page.wait_for_timeout(16)
    dragged = page.evaluate(SHEET)["offset"]
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    return dragged


@pytest.mark.parametrize("theme", ["classic", "dark"])
def test_dragging_the_handle_down_closes_the_drawer(edit_page, theme):
    """המגירה עוקבת אחרי האצבע. גרירה של יותר מ-``SHEET_CLOSE_DRAG_PX`` סוגרת, קצרה ממנה חוזרת למקום, וכלפי מעלה היא לא
    זזה. אחרי הסוף לא נשאר סגנון על האלמנט."""
    with _opened(edit_page, "/edit") as page:
        page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", theme)
        limit = page.evaluate("() => window.MarkdownToolbar.SHEET_CLOSE_DRAG_PX")
        _open_the_menu(page)
        _open_the_sheet(page)
        for distance, stays in ((-40, True), (limit - 20, True), (limit + 20, False)):
            dragged = _drag_the_handle(page, distance)
            assert abs(dragged - max(0, distance)) < 1.5, (distance, dragged)
            state = _sheet(page, stays)
            assert state["covers"] == stays and state["menu"], (distance, state)
            assert page.evaluate("() => document.querySelector('.md-toolbar-sheet').style.transform") == ""


def test_a_second_finger_on_the_handle_does_not_take_over_the_drag(edit_page):
    """הגרירה שייכת לאצבע שהתחילה אותה: אצבע שנייה על הידית לא מזיזה את המגירה, והעזיבה שלה לא מסיימת את הגרירה. ואחרי
    שהראשונה עזבה, הידית מוכנה לגרירה הבאה."""
    with _opened(edit_page, "/edit") as page:
        _open_the_menu(page)
        _open_the_sheet(page)
        cdp = page.context.new_cdp_session(page)
        x, y = page.evaluate(
            "() => { const r = document.querySelector('.md-sheet-grab').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }"
        )

        def fingers(kind, *points):
            """``touchEnd`` מרים רק את האצבעות שברשימה שלו (נמדד: ``touchMove`` שאצבע חסרה בו לא מרים אותה)."""
            cdp.send(
                "Input.dispatchTouchEvent",
                {"type": kind, "touchPoints": [{"x": px, "y": py, "id": i} for i, px, py in points]},
            )
            page.wait_for_timeout(40)
            return page.evaluate(SHEET)

        fingers("touchStart", (1, x, y))
        assert abs(fingers("touchMove", (1, x, y + 40))["offset"] - 40) < 1.5
        beside = x + 30
        fingers("touchStart", (1, x, y + 40), (2, beside, y + 40))
        moved = fingers("touchMove", (1, x, y + 40), (2, beside, y + 140))
        assert abs(moved["offset"] - 40) < 1.5, "האצבע השנייה הזיזה את המגירה"
        page.evaluate(
            "() => { window.__up = 0; document.addEventListener('pointerup', () => { window.__up += 1; }, true); }"
        )
        lifted = fingers("touchEnd", (2, beside, y + 140))
        assert page.evaluate("() => window.__up") == 1, "התנאי של הבדיקה: האצבע השנייה עזבה"
        assert lifted["open"] and lifted["still"] and abs(lifted["offset"] - 40) < 1.5, "האצבע השנייה סיימה את הגרירה"
        assert abs(fingers("touchMove", (1, x, y + 120))["offset"] - 120) < 1.5, "האצבע הראשונה עדיין גוררת"
        fingers("touchEnd", (1, x, y + 120))
        assert not _sheet(page, False)["covers"]

        _open_the_sheet(page)
        assert abs(_drag_the_handle(page, 30) - 30) < 1.5


#: דוגם פריימים אחרי לחיצה על "התראות": כמה המגירה נמוכה מהמקום שלה, ואם המצב כבר "פתוח".
SAMPLE_THE_SHEET = f"""() => new Promise((done) => {{
  const out = [], start = performance.now();
  document.querySelector('[data-md-action="open-sheet"]').click();
  (function frame() {{
    const s = ({SHEET})();
    out.push([s.open, Math.round(s.offset)]);
    if (performance.now() - start < 550) requestAnimationFrame(frame); else done(out);
  }})();
}})"""


@pytest.mark.parametrize("theme", ["classic", "dark"])
def test_the_drawer_rises_from_the_bottom_of_the_menu(edit_page, theme):
    """המצב מתחלף מיד, והתנועה מעליו: המגירה מתחילה מתחת לתפריט ונוחתת עליו. בהפחתת תנועה היא לא
    עוברת באמצע הדרך, והשורות בלי אנימציה."""
    rows = "() => document.querySelector('.md-sheet-list .md-toolbar-item').getAnimations().length"
    with _opened(edit_page, "/edit") as page:
        page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", theme)
        _open_the_menu(page)
        frames = page.evaluate(SAMPLE_THE_SHEET)
        assert all(is_open for is_open, _ in frames), frames
        assert frames[0][1] > 60 and frames[-1][1] == 0, frames
        assert [y for _, y in frames] == sorted((y for _, y in frames), reverse=True), frames
        assert page.evaluate(rows) == 1

        page.emulate_media(reduced_motion="reduce")
        _touch(page, '[data-md-action="close-sheet"]')
        still = [y for _, y in page.evaluate(SAMPLE_THE_SHEET)]
        # בלי תנועה — המגירה סגורה או פתוחה, ואף פעם לא באמצע. בפריים או שניים הראשונים הסגנון עוד הקודם
        assert set(still) <= {0, page.evaluate(SHEET)["menuHeight"]} and still[-1] == 0, still
        assert page.evaluate(rows) == 0


def test_the_drawer_rows_come_in_with_the_scroll(edit_page):
    """שורה שמתחת לקצה הרשימה שקופה, ומתבהרת כשגוללים אליה; בסוף הרשימה גם האחרונה גלויה במלואה."""
    opacity = "() => [...document.querySelectorAll('.md-sheet-list .md-toolbar-item')].map((e) => Number(getComputedStyle(e).opacity))"
    with _opened(edit_page, "/edit") as page:
        _open_the_menu(page)
        _open_the_sheet(page)
        first = page.evaluate(opacity)
        assert first[0] == 1 and first[-1] == 0, first
        page.evaluate("() => { const l = document.querySelector('.md-sheet-list'); l.scrollTop = l.scrollHeight; }")
        page.wait_for_timeout(150)
        assert page.evaluate(opacity)[-1] == 1
        # פתיחה חוזרת מתחילה מראש הרשימה
        _touch(page, '[data-md-action="close-sheet"]')
        _sheet(page, False)
        _open_the_sheet(page)
        assert page.evaluate("() => document.querySelector('.md-sheet-list').scrollTop") == 0


def test_the_drawer_opens_only_by_a_press_and_inserts_with_a_hebrew_name(edit_page):
    """ריחוף ופוקוס כבר לא פותחים את ההתראות. ההודעה אחרי ההוספה קוראת להתראה בשם שלה במסמך, כמו התפריט."""
    with _opened(edit_page, "/edit") as page:
        _open_the_menu(page)
        page.hover('[data-md-action="open-sheet"]')
        page.focus('[data-md-action="open-sheet"]')
        page.wait_for_timeout(300)
        # גם לא רק למראה, בכלל CSS: המגירה עדיין כולה מתחת לתפריט
        state = page.evaluate(SHEET)
        assert not state["open"] and state["offset"] >= state["menuHeight"] - 0.6, state
        page.keyboard.press("Enter")
        _sheet(page, True)
        _touch(page, '[data-md-insert="alert:tip"]')
        assert page.inner_text(".editor-info-status") == "הוזרק: התראה - טיפ"
        assert "::: tip" in page.evaluate("() => window.editorManager.cmInstance.state.doc.toString()")
        assert not page.evaluate(SHEET)["menu"]


#: השוליים משני הצדדים: מחוץ לכרטיס, בין הכרטיס ל-Split View, ובינו לבין העורך (תצוגה כבויה). ``fits`` — הכרטיס לא חורג
#: מהמכל שחותך אותו, ואין גלילה לרוחב.
MARGINS = """() => {
  const box = (e) => (typeof e === 'string' ? document.querySelector(e) : e).getBoundingClientRect();
  const card = box('.glass-card--file-form'), split = box('.split-view'), cm = box('.codemirror-container');
  const host = box(document.querySelector('.glass-card--file-form').parentElement);
  const round = (list) => list.map((v) => Math.round(v * 10) / 10);
  return {
    outside: round([card.left, innerWidth - card.right]), card: round([split.left - card.left, card.right - split.right]),
    near: round([cm.left - split.left, split.right - cm.right]),
    fits: card.left >= host.left && card.right <= host.right && document.documentElement.scrollWidth <= innerWidth && document.body.scrollWidth <= innerWidth,
  };
}"""


@pytest.mark.parametrize("path", ["/edit", "/upload-page"])
def test_the_strips_around_the_editor_are_narrow_from_a_tablet_up(edit_page, path):
    """מרוחב 769 הפסים שסביב העורך הם חצי ממה שהיו, ומה שירד מהם יורד גם מהשטח שמחוץ לכרטיס (ברוחב 1482: 109, ‏33
    ו-14.6 פיקסלים לפני התיקון). ברוחב 768 ומטה שום דבר לא השתנה, ובאף רוחב הכרטיס לא נחתך ואין גלילה לרוחב."""
    with _opened(edit_page, path, size=(1482, 926)) as page:
        for width in (360, 767, 768, 769, 820, 1024, 1330, 1482):
            page.set_viewport_size({"width": width, "height": 926})
            page.wait_for_timeout(80)
            m = page.evaluate(MARGINS)
            assert m["fits"], (width, m)
            if width == 768:
                assert m["card"] == [25, 25] and m["near"] == [14.6, 14.6], m
            if width >= 769:
                assert m["card"] == [17, 17] and m["near"] == [7.8, 7.8], (width, m)
        assert m["outside"] == [86.2, 86.2], m
