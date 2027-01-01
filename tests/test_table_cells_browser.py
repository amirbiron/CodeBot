"""טבלה נגללת לרוחב במקום לשבור מספרים, והעורך הציבורי מנצל את השטח שבצדדים — בדפדפן, בעמוד האמיתי.

**מה היה.** כרומיום מתיר לשבור שורה אחרי מקף, ולכן ``85-100`` ירד לשתי שורות: הטבלה נגללת רק כשאי אפשר לדחוס אותה יותר.
בקובץ המיוצא לא הייתה לטבלה גלילה בכלל, ובטלפון טבלה רחבה מתחה את כל העמוד. הכללים והסיבות — ב-``md-content-layout.css``
וב-``cellFit`` שב-``md-auto-dir-plugin.js``; ``tests/test_table_cell_fit_css.py`` שומר ב-CI שהם זהים בשני הגיליונות.

העמוד מוגש כמו ב-``tests/test_markdown_editor_browser.py`` (``Session``). מדולג כשאין Chromium.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

from _browser_harness import poll  # noqa: E402
from _editor_themes import fake_editor_theme  # noqa: E402
from test_markdown_editor_browser import DRAFT_KEY, Session  # noqa: E402

#: הטאבלט של המשתמש לרוחב, וטלפון.
TABLET, PHONE = 1482, 390

SCORES = """| מדד | ציון | הערות |
|---|---|---|
| מהירות טעינה | 85-100 | האתר נטען מהר במכשירים ניידים, גם ברשת איטית יחסית, אבל אפשר לשפר |
| נגישות | 70-84 | חסרים תיאורים לתמונות ושמות לכפתורים בכמה עמודים חשובים |
"""
WIDE = """| שם | תאריך | טווח | טלפון | אחראי | הערה |
|---|---|---|---|---|---|
| פרויקט ראשון | 2026-12-31 | 1,200-1,500 | 050-123-4567 | ישראל ישראלי | טקסט ארוך שממשיך וממשיך כדי שהתא הזה יהיה ארוך באמת |
"""
TWO_TEXT_COLUMNS = """| נושא | הסבר |
|---|---|
| טקסט ארוך בעמודה הראשונה שממשיך עוד קצת | וגם בעמודה השנייה יש טקסט ארוך שממשיך עוד הרבה מאוד |
"""
DOCUMENT = f"# טבלאות\n\n{SCORES}\n{WIDE}\n{TWO_TEXT_COLUMNS}"

#: לכל טבלה: כמה תאים בלי אף אות נשברו לכמה שורות, רוחב התוכן מול הרוחב שמוצג (של מי שגולל), והרוחב של העמוד.
MEASURE = """(root) => {
  const lines = (cell) => { const r = document.createRange(); r.selectNodeContents(cell);
    return new Set([...r.getClientRects()].map((b) => Math.round(b.top))).size; };
  return {
    page: [document.documentElement.scrollWidth, window.innerWidth],
    tables: [...document.querySelectorAll(root + ' table')].map((t) => {
      const scroller = t.closest('.md-table-scroll') || t;
      return {broken: [...t.querySelectorAll('td')].filter((c) => !/\\p{L}/u.test(c.textContent) && lines(c) > 1).map((c) => c.textContent),
              content: scroller.scrollWidth, shown: scroller.clientWidth};
    }),
  };
}"""


@pytest.fixture(scope="module")
def browser(chromium_executable):
    import webapp.app as wa

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(wa, "_get_shared_theme_cached", fake_editor_theme)
        patch.setattr(wa, "_editor_tidy_page_context", lambda: {"max_chars": 20000, "user_limit": 5, "quota": None})
        with sync_playwright() as pw:
            try:
                b = pw.chromium.launch(**({"executable_path": chromium_executable} if chromium_executable else {}))
            except Exception as exc:  # כשל חולף בהרמה, אחרי שהשער כבר אמר שיש דפדפן
                pytest.skip(f"Chromium לא עלה: {exc}")
            try:
                yield b, wa.app.test_client()
            finally:
                b.close()


@pytest.fixture
def visit(browser):
    b, client = browser
    sessions = []

    def open_editor(width, height=900, *, phone=False, text=None):
        s = Session(b, client, width=width, height=height, mobile=phone)
        sessions.append(s)
        if text is not None:
            stored = json.dumps(json.dumps({"code": text, "savedAt": 1}))
            s.ctx.add_init_script(f"localStorage.setItem('{DRAFT_KEY}', {stored});")
        s.open(wait_preview=not phone)
        return s

    yield open_editor
    for s in sessions:
        s.close()


# --- טבלאות -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("width", [TABLET, PHONE])
def test_numbers_stay_whole_and_a_wide_table_scrolls_inside_itself(visit, width):
    phone = width == PHONE
    s = visit(width, phone=phone, text=DOCUMENT)
    if phone:
        s.page.tap('.split-tabs [data-panel-target="preview"]')
    poll(s.page, "() => document.querySelectorAll('[data-preview-canvas] table').length === 3", "הטבלאות מוצגות")
    m = s.page.evaluate(MEASURE, "[data-preview-canvas]")
    scores, wide, texts = m["tables"]
    assert [t["broken"] for t in m["tables"]] == [[], [], []], m
    assert scores["content"] <= scores["shown"], "הטבלה עם הטווחים נגללת, אף שהיא נכנסת"
    assert wide["content"] > wide["shown"] + 50, m
    # המקרה שקבע את הרוחב המינימלי של תא ארוך: שתי עמודות של טקסט נכנסות בטאבלט בלי גלילה
    assert texts["content"] <= texts["shown"], m
    assert m["page"][0] <= m["page"][1], "העמוד עצמו נמתח לרוחב"
    reached = s.page.evaluate(
        """() => { const t = document.querySelectorAll('[data-preview-canvas] table')[1]; t.scrollLeft = -9999;
          return Math.round(Math.abs(t.scrollLeft)); }"""
    )
    assert abs(reached - (wide["content"] - wide["shown"])) <= 1, "אי אפשר להגיע לסוף הטבלה"


@pytest.mark.parametrize("width", [PHONE, 820, TABLET])
def test_the_exported_file_scrolls_a_wide_table_and_not_the_page(visit, browser, tmp_path, width):
    s = visit(TABLET, text=DOCUMENT)
    s.page.click("[data-md-editor-export-toggle]")
    with s.page.expect_download() as info:
        s.page.click('[data-md-editor-export-action="download"]')
    exported = tmp_path / "document.html"
    info.value.save_as(exported)
    ctx = browser[0].new_context(viewport={"width": width, "height": 900}, is_mobile=width == PHONE)
    try:
        page = ctx.new_page()
        page.goto(exported.as_uri())
        m = page.evaluate(MEASURE, "body")
        assert m["page"] == [width, width], m
        assert [t["broken"] for t in m["tables"]] == [[], [], []], m
        assert m["tables"][1]["content"] > m["tables"][1]["shown"] or width != PHONE, m
        # הרקע של טבלה צרה ממלא את המסגרת שלה: השורות לא קצרות ממנה
        row, box = page.evaluate(
            "() => { const t = document.querySelectorAll('table')[0];"
            " return [t.rows[1].getBoundingClientRect().width, t.closest('.md-table-scroll').clientWidth]; }"
        )
        assert abs(row - box) <= 1, (row, box)
    finally:
        ctx.close()


#: לכל טבלה, כמה תאים יוצאים מהעטיפה שלה. בדף מודפס אין גלילה: כשהעטיפה חותכת הם נעלמים, וכשלא — הם יוצאים לשוליים של הדף.
CUT = """() => [...document.querySelectorAll('.md-table-scroll')].map((box) => {
  const frame = box.getBoundingClientRect();
  return [...box.querySelectorAll('td')].filter((c) => {
    const r = c.getBoundingClientRect(); return r.left < frame.left - 1 || r.right > frame.right + 1; }).length;
})"""


@pytest.mark.parametrize("width", [718, 1047], ids=["portrait", "landscape"])
def test_the_printed_file_cuts_nothing(visit, browser, tmp_path, width):
    """בדף מודפס ובשמירה ל-PDF אין גלילה. הרוחבים הם A4 ב-96dpi בלי השוליים של כרומיום."""
    s = visit(TABLET, text=DOCUMENT)
    s.page.click("[data-md-editor-export-toggle]")
    with s.page.expect_download() as info:
        s.page.click('[data-md-editor-export-action="download"]')
    exported = tmp_path / "document.html"
    info.value.save_as(exported)
    ctx = browser[0].new_context(viewport={"width": width, "height": 900})
    try:
        page = ctx.new_page()
        page.goto(exported.as_uri())
        page.emulate_media(media="print")
        assert page.evaluate(CUT) == [0, 0, 0]
        m = page.evaluate(MEASURE, "body")
        assert m["page"][0] <= width, m
        # בקרה: עם הכללים של המסך, הבדיקה רואה את התאים שנחתכים
        page.add_style_tag(content=".md-table-scroll { overflow-x: auto } [data-md-cell] { white-space: nowrap }")
        assert page.evaluate(CUT)[1] > 0
    finally:
        ctx.close()


# --- רוחב העורך -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("width, margin", [(1280, 33), (TABLET, 67), (1920, 213)])
def test_the_editor_takes_a_third_of_the_empty_space_on_each_side(visit, width, margin):
    """השוליים מהקצה ועד ה-Split View; עד השינוי: 33, ‏101 ו-320. הכותרת מיושרת איתו, והסרגל העליון של האתר לא זז."""
    s = visit(width)
    box = s.page.evaluate(
        """() => { const side = (sel) => { const r = document.querySelector(sel).getBoundingClientRect();
            return [Math.round(r.left), Math.round(innerWidth - r.right)]; };
          return {editor: side('#livePreviewRoot'), title: side('.md-editor-page__header'), about: side('.md-editor-page__about'),
                  nav: side('.navbar .container'), page: [document.documentElement.scrollWidth, innerWidth]}; }"""
    )
    assert all(abs(x - margin) <= 1 for x in box["editor"]), box
    assert box["title"] == box["editor"] == box["about"], box
    nav = max(round(width * 0.01), round((width - 1320) / 2))
    assert all(abs(x - nav) <= 1 for x in box["nav"]), box
    assert box["page"][0] == box["page"][1], box


# --- הסרגלים בטלפון ----------------------------------------------------------------------------------------------------

#: הכפתורים שבסרגל ה-MD ובשורת ההעתקה: הטקסט שרואים, והשם לקורא מסך.
BUTTONS = """() => {
  const seen = (b) => [...b.querySelectorAll('span:not(.item-icon)')].filter((s) => {
    const r = s.getBoundingClientRect(); return r.width > 1.5 && r.height > 1.5 && /\\p{L}/u.test(s.textContent) && getComputedStyle(s).display !== 'none'; })
    .map((s) => s.textContent.trim())[0] || '';
  const rows = {};
  document.querySelectorAll('.md-toolbar-dropdown > .md-toolbar-item, .md-toolbar-submenu-trigger > .md-toolbar-item, .btn-editor-clip')
    .forEach((b) => { const r = b.getBoundingClientRect(); rows[(b.querySelector('.item-label, :scope > span:not(.item-icon)') || {textContent: b.getAttribute('aria-label')}).textContent.trim()] =
      {seen: seen(b), top: Math.round(r.top), height: Math.round(r.height), left: r.left, right: r.right}; });
  return rows; }"""

INSERT = ["טבלה", "קישור חכם", "מארקר", "קיפול", "רשימת משימות", "התראות"]


@pytest.mark.parametrize("width", [360, PHONE, 412])
def test_on_a_phone_the_toolbar_is_one_row_of_icons_with_the_tabs_below(visit, width):
    s = visit(width, height=844, phone=True)
    b = s.page.evaluate(BUTTONS)
    assert [b[name]["seen"] for name in INSERT] == [""] * 6, b
    assert len({b[name]["top"] for name in INSERT}) == 1, "האימוג'ים לא בשורה אחת"
    assert b["תעשה סדר"]["seen"] == "תעשה סדר" and b["בחר הכל"]["seen"] == "בחר הכל", b
    assert b["העתק"]["seen"] == b["הדבק"]["seen"] == "", b
    assert len({b[name]["height"] for name in ("בטל", "בצע שוב", "בחר הכל", "העתק", "הדבק")}) == 1, b

    row = s.page.evaluate(
        """() => { const r = (sel) => { const x = document.querySelector(sel).getBoundingClientRect();
            return {left: x.left, right: x.right, top: x.top, bottom: x.bottom}; };
          return {tabs: r('.split-tabs'), tidy: r('[data-tidy-open]'), first: r('.md-toolbar-item'), bar: r('.split-toolbar'),
                  page: [document.documentElement.scrollWidth, innerWidth]}; }"""
    )
    assert row["tabs"]["top"] >= row["first"]["bottom"], row
    # הלשוניות מימין, "תעשה סדר" משמאל, באותה שורה, והרקע של הלשוניות לא נמתח עד אליו
    assert row["tabs"]["left"] > row["tidy"]["right"] + 10, row
    assert row["tidy"]["top"] < row["tabs"]["bottom"] and row["tabs"]["top"] < row["tidy"]["bottom"], row
    assert row["page"][0] == row["page"][1], row

    # הטקסט שהוסתר מהעין נשאר השם של הכפתור
    for name in (*INSERT, "העתק", "הדבק"):
        assert s.page.get_by_role("button", name=name).first.is_visible(), name
    # ותפריט ההתראות, שהכפתור שלו עכשיו ליד קצה המסך, נפתח כולו על המסך ועם הטקסט
    s.page.tap('[data-md-action="toggle-submenu"]')
    poll(s.page, "() => getComputedStyle(document.querySelector('.md-toolbar-submenu')).visibility === 'visible'", "התפריט נפתח")
    menu = s.page.evaluate(
        """() => { const m = document.querySelector('.md-toolbar-submenu'), r = m.getBoundingClientRect();
          return {left: r.left, right: r.right, vw: innerWidth,
                  labels: [...m.querySelectorAll('.item-label')].every((l) => l.getBoundingClientRect().width > 10)}; }"""
    )
    assert menu["left"] >= 0 and menu["right"] <= menu["vw"] and menu["labels"], menu
    assert s.errors == []


def test_from_a_tablet_up_every_button_keeps_its_text(visit):
    s = visit(768, height=1000)
    b = s.page.evaluate(BUTTONS)
    for name in (*INSERT, "תעשה סדר", "בחר הכל", "העתק", "הדבק"):
        assert b[name]["seen"] == name, b
    assert s.page.is_visible('[data-action="toggle-live-preview"]')
    assert s.page.inner_text('[data-action="toggle-live-preview"]').strip() == "הסתר תצוגה"
