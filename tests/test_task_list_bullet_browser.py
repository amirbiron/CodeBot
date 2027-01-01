"""פריט משימה (``- [ ]``) מוצג עם הצ'קבוקס בלבד, בלי נקודה, ומשימה ממוספרת (``1. [ ]``) שומרת על המספר — בכרומיום אמיתי,
בכל משטח שמציג משימות.

**שני הבאגים.** בתצוגת המסמך ובתצוגה החיה ל-``li`` של משימה לא היה כלל משלו, והדפדפן צייר נקודה ליד הצ'קבוקס. ובדפדפן
הריפו ובקובץ המיוצא היה כלל, אבל הוא חל על כל רשימה, ולכן במשימה ממוספרת נעלם המספר. **התיקון** הוא אותו תנאי, ``ul >``,
בגיליון של כל משטח: ``md-content-layout.css``, ``markdown-preview.css`` ו-``export/_editor_export_styles.css``.

**המשטחים, בעמודים האמיתיים**, דרך הכלים של ``tests/test_md_auto_dir_browser.py``: ``/md/<id>``, התצוגה החיה ב-``/edit/<id>``
ודפדפן הריפו; והקובץ שיורד מ"הורד HTML" בעורך הציבורי, כשהוא נפתח לבד. עמוד ההעלאה והתצוגה החיה בעורך הציבורי לא נמדדים
כאן: הם טוענים את אותו partial כמו עמוד העריכה, ``_live_preview_styles.html``, ו-``tests/sticky-notes-target.test.js`` מוודא
את זה.

מדולג כשאין Chromium (וב-CI אין: ראו ``docs/testing.rst``).
"""

from __future__ import annotations

import json

import pytest
from bson import ObjectId

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import open_admin_page, poll
from _styled_export_harness import open_file

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from test_markdown_editor_browser import DRAFT_KEY  # noqa: E402
from test_md_auto_dir_browser import ROOTS, TABLET, markdown_site, surface_page  # noqa: E402

FILE_OID = ObjectId("0123456789abcdef0123ad13")

MARKDOWN = """# משימות

- [ ] משימה
  - [x] תת-משימה
  - רגיל מתחת למשימה
- רגיל

1. [ ] משימה ממוספרת
2. ממוספר רגיל
"""

#: הטקסט של כל פריט, בלי הרשימה שמקוננת בו ← הסמן שלו, הקצה הימני שלו, ואם יש בו צ'קבוקס.
MARKERS_JS = """(root) => {
  const items = [...document.querySelectorAll(root + ' li')].map((li) => {
    const own = li.cloneNode(true);
    own.querySelectorAll('ul, ol').forEach((list) => list.remove());
    return [own.textContent.trim(), {marker: getComputedStyle(li).listStyleType, right: li.getBoundingClientRect().right, box: !!own.querySelector('input[type="checkbox"]')}];
  });
  return items.length ? {ok: true, items: Object.fromEntries(items)} : 'not rendered yet';
}"""


@pytest.fixture(scope="module")
def site(admin_live_server, chromium_executable):
    with markdown_site(admin_live_server, chromium_executable, FILE_OID, MARKDOWN) as opened_site:
        yield opened_site


def _exported_items(browser, server, tmp_path) -> dict:
    """הפריטים בקובץ שיורד מהעורך הציבורי, אחרי שהמסמך נטען בו כטיוטה."""
    draft = {DRAFT_KEY: json.dumps({"code": MARKDOWN, "savedAt": 1})}
    page, _touch = open_admin_page(browser, server, "/markdown-editor", viewport=TABLET, local_storage=draft)
    try:
        poll(page, MARKERS_JS, "הטיוטה מוצגת בתצוגה החיה", ROOTS["live_preview"])
        page.click("[data-md-editor-export-toggle]")
        with page.expect_download() as info:
            page.click('[data-md-editor-export-action="download"]')
        exported = tmp_path / "tasks.html"
        info.value.save_as(exported)
    finally:
        page.context.close()
    context, file_page, _attempts, _dialogs = open_file((browser, None), exported)
    try:
        return poll(file_page, MARKERS_JS, "הקובץ המיוצא נפתח", "main.container")["items"]
    finally:
        context.close()


@pytest.mark.parametrize("surface", ["md_preview", "live_preview", "repo_browser", "export"])
def test_a_task_has_a_checkbox_instead_of_a_bullet_and_other_items_keep_theirs(site, surface, tmp_path):
    browser, server = site
    if surface == "export":
        items = _exported_items(browser, server, tmp_path)
    else:
        with surface_page(surface, browser, server, FILE_OID, MARKDOWN) as (page, _console):
            items = poll(page, MARKERS_JS, f"{surface}: התוכן רונדר", ROOTS[surface])["items"]
    # תנאי מקדים: המשימות רונדרו כצ'קבוקס, והפריטים הרגילים לא.
    assert {text for text, item in items.items() if item["box"]} == {"משימה", "תת-משימה", "משימה ממוספרת"}, items
    assert {items["משימה"]["marker"], items["תת-משימה"]["marker"]} == {"none"}, items
    assert items["רגיל"]["marker"] == "disc", items
    assert items["רגיל מתחת למשימה"]["marker"] not in ("none", "decimal"), items
    assert items["משימה ממוספרת"]["marker"] == "decimal", items
    # ובמקום של פריט ממוספר רגיל: בדפדפן הריפו משימה בלי נקודה נמשכת לשוליים, ומשימה ממוספרת הייתה נמשכת על המספר שלה.
    assert abs(items["משימה ממוספרת"]["right"] - items["ממוספר רגיל"]["right"]) < 0.5, items
