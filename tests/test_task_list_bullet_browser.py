"""פריט משימה (``- [ ]``) מוצג עם הצ'קבוקס בלבד, בלי נקודה, ומשימה ממוספרת (``1. [ ]``) שומרת על המספר — בכרומיום אמיתי,
בכל משטח שמציג משימות.

**שני הבאגים.** בתצוגת המסמך ובתצוגה החיה ל-``li`` של משימה לא היה כלל משלו, והדפדפן צייר נקודה ליד הצ'קבוקס. ובדפדפן
הריפו ובקובץ המיוצא היה כלל, אבל הוא חל על כל רשימה, ולכן במשימה ממוספרת נעלם המספר. **התיקון** הוא אותו תנאי, ``ul >``,
בגיליון של כל משטח: ``md-content-layout.css``, ``markdown-preview.css`` ו-``export/_editor_export_styles.css``.

**והמקום של הצ'קבוקס.** אחרי שהנקודה ירדה, הטקסט של משימה עדיין התחיל כ-25 פיקסלים אחרי הטקסט של פריט רגיל. בתצוגת המסמך,
בתצוגה החיה ובקובץ המיוצא הצ'קבוקס יושב עכשיו במקום של הנקודה (``--task-box-start``).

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
from _browser_harness import SHOWN_ROWS_JS, STILL_GOING_JS, open_admin_page, poll
from _styled_export_harness import open_file

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from test_markdown_editor_browser import DRAFT_KEY  # noqa: E402
from test_md_auto_dir_browser import ROOTS, TABLET, markdown_site, surface_page  # noqa: E402

FILE_OID = ObjectId("0123456789abcdef0123ad13")

#: נשבר לשתי שורות לפחות בכל משטח, גם בתצוגה החיה, שהיא חצי מסך.
LONG_TAIL = " שנמשכת לשורה נוספת" * 12
LONG, LOOSE_LONG = "משימה ארוכה" + LONG_TAIL, "משימה ארוכה מרווחת" + LONG_TAIL
NUMBERED_LOOSE_LONG = "ממוספרת ארוכה מרווחת" + LONG_TAIL

MARKDOWN = f"""# משימות

- [ ] משימה
  - [x] תת-משימה
  - רגיל מתחת למשימה
- רגיל
- [ ] {LONG}

1. [ ] משימה ממוספרת
2. ממוספר רגיל

* [ ] משימה מרווחת

* רגיל מרווח

* [ ] {LOOSE_LONG}

1. [ ] ממוספרת מרווחת

2. [ ] {NUMBERED_LOOSE_LONG}
"""

#: הטקסט של כל פריט, בלי הרשימה שמקוננת בו ← הסמן שלו, הקצה הימני שלו, אם יש בו צ'קבוקס ואיפה הצ'קבוקס מתחיל, ואיפה
#: מתחילה כל שורת מסך של הטקסט (``starts``; בפריט שמקוננת בו רשימה, גם השורות שלה, אחרי השורות שלו). רק כשאין אנימציה
#: שרצה על התוכן או על מה שמכיל אותו: בתצוגת המסמך הוא נכנס מוקטן, והמרחקים באמצע הכניסה קטנים מהאמיתיים.
MARKERS_JS = """(root) => {
  const rows = """ + SHOWN_ROWS_JS + """;
  const going = """ + STILL_GOING_JS + """, content = document.querySelector(root);
  if (!content) return 'no content yet';
  const moves = (a) => going(a) && (a.effect.target.contains(content) || content.contains(a.effect.target));
  if (document.getAnimations().some(moves)) return 'animations are running';
  const items = [...document.querySelectorAll(root + ' li')].map((li) => {
    const own = li.cloneNode(true);
    own.querySelectorAll('ul, ol').forEach((list) => list.remove());
    const box = own.querySelector('input[type="checkbox"]') && li.querySelector('input[type="checkbox"]');
    return [own.textContent.trim(), {marker: getComputedStyle(li).listStyleType, right: li.getBoundingClientRect().right,
      box: !!box, boxStart: box && box.getBoundingClientRect().right, starts: rows(li).map((row) => row.right)}];
  });
  return items.length ? {ok: true, items: Object.fromEntries(items)} : 'not rendered yet';
}"""


@pytest.fixture(scope="module")
def site(admin_live_server, chromium_executable):
    with markdown_site(admin_live_server, chromium_executable, FILE_OID, MARKDOWN) as opened_site:
        yield opened_site


def _exported_items(browser, server, tmp_path) -> dict:
    """הפריטים בקובץ שיורד מהעורך הציבורי, אחרי שהמסמך נטען בו כטיוטה. הקובץ נמדד ברוחב של טלפון צר: לפסקאות שלו יש
    ``justify``, ובשורה קצרה יש פחות רווחים שמתחלקים במתיחה. ב-1280 היא יצאה כאן קטנה מפיקסל, והבדיקה לא ראתה אותה."""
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
        file_page.set_viewport_size({"width": 360, "height": 800})
        return poll(file_page, MARKERS_JS, "הקובץ המיוצא נפתח", "main.container")["items"]
    finally:
        context.close()


def _items(site, surface: str, tmp_path) -> dict:
    browser, server = site
    if surface == "export":
        return _exported_items(browser, server, tmp_path)
    with surface_page(surface, browser, server, FILE_OID, MARKDOWN) as (page, _console):
        return poll(page, MARKERS_JS, f"{surface}: התוכן רונדר", ROOTS[surface])["items"]


@pytest.mark.parametrize("surface", ["md_preview", "live_preview", "repo_browser", "export"])
def test_a_task_has_a_checkbox_instead_of_a_bullet_and_other_items_keep_theirs(site, surface, tmp_path):
    items = _items(site, surface, tmp_path)
    tasks = {"משימה", "תת-משימה", LONG, "משימה מרווחת", LOOSE_LONG}
    numbered = {"משימה ממוספרת", "ממוספרת מרווחת", NUMBERED_LOOSE_LONG}
    # תנאי מקדים: המשימות רונדרו כצ'קבוקס, והפריטים הרגילים לא.
    assert {text for text, item in items.items() if item["box"]} == tasks | numbered, items
    assert {items[task]["marker"] for task in tasks} == {"none"}, items
    assert items["רגיל"]["marker"] == items["רגיל מרווח"]["marker"] == "disc", items
    assert items["רגיל מתחת למשימה"]["marker"] not in ("none", "decimal"), items
    assert {items[task]["marker"] for task in numbered} == {"decimal"}, items
    # ובמקום של פריט ממוספר רגיל: בדפדפן הריפו משימה בלי נקודה נמשכת לשוליים, ומשימה ממוספרת הייתה נמשכת על המספר שלה.
    assert abs(items["משימה ממוספרת"]["right"] - items["ממוספר רגיל"]["right"]) < 0.5, items


@pytest.mark.parametrize("surface", ["md_preview", "live_preview", "export"])
def test_the_text_of_a_task_starts_where_the_text_of_a_regular_item_starts(site, surface, tmp_path):
    """הצ'קבוקס יושב במקום של הנקודה, ולכן הטקסט של משימה מתחיל באותו קו כמו הטקסט של פריט רגיל — גם בשורה השנייה
    שלו, וגם ברשימה עם שורות ריקות, שבה הצ'קבוקס עטוף גם ב-``p``. במשימה ממוספרת המקום תפוס: שם הצ'קבוקס נשאר אחרי
    המספר, במקום שבו מתחיל הטקסט של פריט ממוספר רגיל. דפדפן הריפו לא כאן: יש לו משיכה משלו, על ה-``li``."""
    items = _items(site, surface, tmp_path)
    starts = {text: item["starts"] for text, item in items.items()}
    # תנאי מקדים: המשימות הארוכות באמת נשברו לכמה שורות.
    assert min(len(starts[text]) for text in (LONG, LOOSE_LONG, NUMBERED_LOOSE_LONG)) > 1, starts
    for regular, lines in {
        "רגיל": [starts["משימה"][0], *starts[LONG]],
        "רגיל מתחת למשימה": starts["תת-משימה"],
        "רגיל מרווח": [*starts["משימה מרווחת"], *starts[LOOSE_LONG]],
    }.items():
        assert [line for line in lines if abs(line - starts[regular][0]) > 1] == [], (regular, starts)
    assert abs(items["משימה ממוספרת"]["boxStart"] - starts["ממוספר רגיל"][0]) <= 1, items
    # והטקסט אחרי הצ'קבוקס — באותו מקום בכל המשימות הממוספרות, קצרות וארוכות.
    after_box = {text: starts[text][0] for text in ("משימה ממוספרת", "ממוספרת מרווחת", NUMBERED_LOOSE_LONG)}
    assert max(after_box.values()) - min(after_box.values()) <= 1, after_box
