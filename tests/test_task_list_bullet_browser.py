"""פריט משימה (``- [ ]``) מוצג עם הצ'קבוקס בלבד, בלי נקודה — בכרומיום אמיתי, בתצוגת המסמך ובתצוגה החיה.

**הבאג.** ל-``li`` של משימה לא היה כלל משלו, והדפדפן צייר לידו את התבליט הרגיל של הרשימה, ליד הצ'קבוקס. **התיקון** הוא
``#md-content ul > .task-list-item`` ב-``md-content-layout.css``, ששתי התצוגות טוענות.

**המשטחים, בעמודים האמיתיים**, דרך הכלים של ``tests/test_md_auto_dir_browser.py``: ``/md/<id>``, והתצוגה החיה ב-``/edit/<id>``.
עמוד ההעלאה והעורך הציבורי לא נמדדים כאן: הם טוענים את אותו partial, ``_live_preview_styles.html``, ו-
``tests/sticky-notes-target.test.js`` מוודא את זה.

מדולג כשאין Chromium (וב-CI אין: ראו ``docs/testing.rst``).
"""

from __future__ import annotations

import pytest
from bson import ObjectId

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import poll

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from test_md_auto_dir_browser import ROOTS, markdown_site, surface_page  # noqa: E402

FILE_OID = ObjectId("0123456789abcdef0123ad13")

MARKDOWN = """# משימות

- [ ] משימה
  - [x] תת-משימה
  - רגיל מתחת למשימה
- רגיל

1. [ ] משימה ממוספרת
"""

#: הטקסט של כל פריט, בלי הרשימה שמקוננת בו ← הסמן שלו, ואם יש בו צ'קבוקס.
MARKERS_JS = """(root) => {
  const items = [...document.querySelectorAll(root + ' li')].map((li) => {
    const own = li.cloneNode(true);
    own.querySelectorAll('ul, ol').forEach((list) => list.remove());
    return [own.textContent.trim(), {marker: getComputedStyle(li).listStyleType, box: !!own.querySelector('input[type="checkbox"]')}];
  });
  return items.length ? {ok: true, items: Object.fromEntries(items)} : 'not rendered yet';
}"""


@pytest.fixture(scope="module")
def site(admin_live_server, chromium_executable):
    with markdown_site(admin_live_server, chromium_executable, FILE_OID, MARKDOWN) as opened_site:
        yield opened_site


@pytest.mark.parametrize("surface", ["md_preview", "live_preview"])
def test_a_task_has_a_checkbox_instead_of_a_bullet_and_other_items_keep_theirs(site, surface):
    browser, server = site
    with surface_page(surface, browser, server, FILE_OID, MARKDOWN) as (page, _console):
        items = poll(page, MARKERS_JS, f"{surface}: התוכן רונדר", ROOTS[surface])["items"]
    # תנאי מקדים: המשימות רונדרו כצ'קבוקס, והפריטים הרגילים לא.
    assert {text for text, item in items.items() if item["box"]} == {"משימה", "תת-משימה", "משימה ממוספרת"}, items
    assert {items["משימה"]["marker"], items["תת-משימה"]["marker"]} == {"none"}, items
    assert items["רגיל"]["marker"] == "disc", items
    assert items["רגיל מתחת למשימה"]["marker"] not in ("none", "decimal"), items
    assert items["משימה ממוספרת"]["marker"] == "decimal", items
