"""כתובת בקישור ושורה שכולה באנגלית בפתק — בכרומיום אמיתי, בעמודים האמיתיים: לוח, ופתק ריפו.

**מה נבדק.** כתובת בפתק מוצגת משמאל לימין, כמו במסמך ולפי אותו כלל (``utils/rtl-code.js``; הבאג, המדידה והבקרה — ב-
``tests/test_url_link_browser.py``), ושורה באנגלית מוצגת עם הפיסוק בסוף ונשארת מיושרת לימין: עד התיקון ``It is short.`` הוצג
בפתק ``.It is short``. ה-HTML שהמנוע בונה, וההשוואה שלו לתצוגת המסמך, נבדקים ב-node (``tests/sticky-notes-target.test.js``).

**ובנפרד מהקובץ של המסמך**, כי שם דפדפן אחד פתוח לכל הבדיקות, והכלים של הלוח ושל דפדפן הריפו מרימים דפדפן משלהם —
ו-Playwright לא מרים שניים באותו חוט.

מדולג כשאין Chromium (וב-CI אין: ראו ``docs/testing.rst``).
"""

from __future__ import annotations

import contextlib

import pytest

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import (
    SHOWN_ROWS_JS,
    URL_STATE_JS,
    assert_wrapped_from_the_left,
    copied_to_clipboard,
    poll,
    shown_rtl,
    struck_through,
)

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from test_note_menu_pages_browser import board_note, board_page  # noqa: E402
from test_repo_notes_browser import LANDSCAPE, FakeRepoApi, repo_note, repo_page  # noqa: E402
from test_url_link_browser import (  # noqa: E402
    CONTROL_JS,
    DOMAIN,
    ENCODED,
    EXPLICIT,
    HEBREW,
    HITS_JS,
    LABEL,
    LABEL_JS,
    OLD,
    SHOWN_DOMAIN,
    SHOWN_EXPLICIT,
    SHOWN_HEBREW,
    SITE,
    SLASH,
    in_sentence,
)

#: בפתק הכתובת מוצגת כמו שהוקלדה, ולכן הכתובת המקודדת נשארת מקודדת — ארוכה, ונשברת לכמה שורות.
NOTE = "\n".join([
    f"ראו {HEBREW} כאן",
    f"ראו {SLASH} כאן",
    f"ראו {DOMAIN} כאן",
    f"ראו [{EXPLICIT}]({EXPLICIT}) כאן",
    f"הנה {ENCODED}",
    f"- [x] נסגר {OLD} היום",
    f"[{LABEL}]({SITE}label)",
    "It is short.",
    "# Is it short?",
    "- An item, done.",
    "- [ ] Ship it now!",
    "> Quote me.",
    "    Indented, too.",
    "שורה עם English.",
    "::: note Read this first!",
    "תוכן",
    ":::",
    "::: details Open me, please.",
    "תוכן",
    ":::",
])
NOTE_SENTENCES = {
    HEBREW: in_sentence(SHOWN_HEBREW),
    SLASH: in_sentence(SLASH),
    DOMAIN: in_sentence(SHOWN_DOMAIN),
    EXPLICIT: in_sentence(SHOWN_EXPLICIT),
}
#: שורות באנגלית בפתק, אחת מכל סוג שורה — כל אחת נראית בדיוק כמו שנכתבה.
ENGLISH = ["It is short.", "Is it short?", "An item, done.", "Ship it now!", "Quote me.", "Indented, too.",
           "Read this first!", "Open me, please."]

ENGLISH_JS = """([root, texts]) => {
  const rowsOf = """ + SHOWN_ROWS_JS + """;
  const host = document.querySelector(root);
  const holders = [...host.querySelectorAll('.sticky-task-line')];
  const out = {};
  for (const t of [...texts, 'שורה עם English.']) {
    const line = holders.find((el) => el.textContent.includes(t));
    const part = line.querySelector('.sticky-task-text, .sticky-md-li-body, .sticky-md-alert-label') || line;
    const s = getComputedStyle(part), b = part.getBoundingClientRect(), rows = rowsOf(part);
    out[t] = {shown: rows.map((r) => r.text), dir: line.getAttribute('dir'),
      gap: Math.round(b.right - parseFloat(s.paddingRight) - parseFloat(s.borderRightWidth) - rows[0].right)};
  }
  return out;
}"""


@contextlib.contextmanager
def _note_page(name, server, executable):
    """הפתק ב-``name`` (``board`` / ``repo``) פתוח בעמוד האמיתי. מחזיר ``(page, root)``."""
    size = {"width": 620, "height": 620}
    if name == "board":
        note = {**board_note("n1", y=20), "content": NOTE, "size": size}
        with board_page(server, executable, [note]) as page:
            yield page, '#boardSurface .sticky-note[data-note-id="n1"]'
    else:
        path = "docs/direction.md"
        note = {**repo_note("r1", y=20, path=path), "content": NOTE, "size": size}
        api = FakeRepoApi(path, "# מסמך\n\nפסקה.\n", notes=[note])
        with repo_page(server, executable, api, LANDSCAPE, md_preview=True) as (page, _touch):
            yield page, '#code-viewer-container .sticky-note[data-note-id="r1"]'


@pytest.mark.parametrize("surface", ["board", "repo"])
def test_an_address_and_an_english_line_in_a_note(surface, admin_live_server, chromium_executable):
    with _note_page(surface, admin_live_server, chromium_executable) as (page, root):
        links = poll(page, URL_STATE_JS, f"הפתק רונדר ({surface})", [root, [*NOTE_SENTENCES, ENCODED, OLD]])["links"]
        control = {text: page.evaluate(CONTROL_JS, [root, text]) for text in (HEBREW, SLASH)}
        label = page.evaluate(LABEL_JS, [root, LABEL])
        english = page.evaluate(ENGLISH_JS, [root, ENGLISH])
        copied = {text: copied_to_clipboard(page, admin_live_server.base_url, f"{root} a", text)
                  for text in (*NOTE_SENTENCES, ENCODED)}
        hits = page.evaluate(HITS_JS, [root, "example.com/תחקור-איך-נבנה/אוט"])
        struck = {text: struck_through(page, page.locator(f"{root} a", has_text=text)) for text in (OLD, SLASH)}

    for text, line in NOTE_SENTENCES.items():
        assert [row["text"] for row in links[text]["line"]] == [line], (text, links[text])
    for text, line in control.items():
        assert [row["text"] for row in line] != [NOTE_SENTENCES[text]], f"בקרה: בלי התיקון הסדר חייב לצאת אחר — {line}"
    assert_wrapped_from_the_left(links[ENCODED])
    assert links[HEBREW]["href"] == HEBREW, "הכתובת בפתק נשמרת כמו שהוקלדה"
    assert copied == {text: text for text in copied}
    assert hits == {"count": 1, "text": "example.com/תחקור-איך-נבנה/אוט"}, hits
    assert struck == {OLD: True, SLASH: False}, f"הקו של משימה שסומנה: {struck}"
    assert label == {"shown": [label["reference"]], "reference": label["reference"], "boxed": False, "children": 0}, label

    for text in ENGLISH:
        line = english[text]
        assert line["shown"] == [text], f"הפיסוק לא בסוף המשפט: {line}"
        assert line["dir"] is None, f"השורה עצמה נשארת בלי dir: {text!r} {line}"
    # מיושרת לימין: עד הקצה, חוץ משתיים שיש להן מה שלפני הטקסט, מימין — ההזחה של שורה מוזחת, והמשולש של בלוק מתקפל.
    gaps = {text: english[text]["gap"] for text in ENGLISH}
    assert 8 < gaps.pop("Indented, too.") < 30 and 8 < gaps.pop("Open me, please.") < 30, english
    assert set(gaps.values()) == {0}, gaps
    assert english["שורה עם English."]["shown"] == [".English " + shown_rtl("שורה עם")], "שורה עם עברית לא משתנה"


def test_a_tap_on_a_hebrew_part_of_an_address_opens_it_and_does_not_start_editing(admin_live_server, chromium_executable):
    with _note_page("board", admin_live_server, chromium_executable) as (page, root):
        poll(page, URL_STATE_JS, "הפתק רונדר", [root, [HEBREW]])
        page.context.route("**/*", lambda route: route.abort())     # הלשונית שנפתחת לא יוצאת לרשת
        with page.context.expect_page() as popup:
            page.locator(f"{root} a bdi", has_text="תחקור-איך-נבנה").tap()
        popup.value.close()
        editing = page.evaluate("(root) => document.activeElement === document.querySelector(root + ' .sticky-note-content')", root)
    assert editing is False, "לחיצה על קישור אינה נכנסת לעריכה"
