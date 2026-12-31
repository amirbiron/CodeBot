"""כתובת בקישור מוצגת משמאל לימין — בכרומיום אמיתי, בכל תצוגת מסמך.

**הבאג.** כתובת נקראת משמאל לימין, והקישור ירש את הכיוון של העמוד: הלוכסן שבסוף ``https://example.com/docs/`` הוצג לפני
ה-``https``, בכתובת עם עברית האתר הוצג בקצה הימני וההמשך ברח ממנו שמאלה, וכתובת ארוכה שנשברה לכמה שורות התחילה בכל שורה
ממקום אחר. **התיקון** הוא הכלל שב-``utils/rtl-code.js`` (``isUrlLink``, ``urlParts``), שתצוגות המסמך והפתק שואלים שניהם.

**המשטחים.** ארבע תצוגות המסמך — אותן שמודד ``tests/test_md_auto_dir_browser.py``, ודרך הכלים שלו. אותה מדידה
(``URL_STATE_JS`` ב-``tests/_browser_harness.py``) רצה גם על הפתק (``tests/test_sticky_url_link_browser.py``), על הקובץ המיוצא
(``tests/test_markdown_editor_export_browser.py``), על תגובה בשרשור (``tests/test_note_threads_browser.py``) ועל פתק בתוך
Claude (``tests/test_mcp_note_view_browser.py``).

**המדידה היא של הציור, לא של ה-DOM:** השורה כפי שהיא נראית, תו אחר תו משמאל לימין, ולא התגיות. מה שיוצא ב-HTML נבדק
ב-node (``tests/md-auto-dir-plugin.test.js``, ``tests/sticky-notes-target.test.js``), שרץ ב-CI. **ריצת בקרה באותו עמוד:** אותו
קישור בלי הקופסה ובלי החלוקה, כמו לפני התיקון, חייב לצאת בסדר אחר — אחרת המדידה לא מבחינה בין שני המצבים.

**מה לא נבדק כאן:** ספארי ופיירפוקס — יש כאן רק כרומיום. והעורך עצמו (CodeMirror), שלא עובר דרך הכלל.

מדולג כשאין Chromium (וב-CI אין: ראו ``docs/testing.rst``).
"""

from __future__ import annotations

from urllib.parse import quote

import pytest
from bson import ObjectId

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

from test_md_auto_dir_browser import ROOTS, markdown_site, surface_page  # noqa: E402

SITE = "https://example.com/"
#: כתובת עם שני חלקים סמוכים בעברית, כמו שהדפדפן מעתיק אותה משורת הכתובת. בתצוגת המסמך היא מוצגת מפוענחת.
HEBREW = SITE + "תחקור-איך-נבנה/אוטומציה-בקלות"
ENCODED = SITE + quote("תחקור-איך-נבנה") + "/" + quote("אוטומציה-בקלות")
SLASH = SITE + "docs/"
DOMAIN = "https://דוגמה.קום/נתיב"
EXPLICIT = SITE + "מדריך/"
LONG = SITE + "a-long-path/" + "and-another-segment/" * 14 + "index.html?first=1&second=2#the-end"
MARKED = SITE + "marked/" + "and-another-segment/" * 14 + "end"
OLD = SITE + "old/"
IN_CELL = SITE + "cell/" + "and-another-segment/" * 14 + "end"
SHORT_CELL = SITE + "short-cell/"
LABEL = "התיעוד של Markdown."


#: מה שנראה על המסך, משמאל לימין, במשפט "ראו <כתובת> כאן": הכתובת במקומה בתוך המשפט, והיא עצמה משמאל לימין.
def in_sentence(address: str) -> str:
    return f"{shown_rtl('כאן')} {address} {shown_rtl('ראו')}"


SHOWN_HEBREW = SITE + shown_rtl("תחקור-איך-נבנה") + "/" + shown_rtl("אוטומציה-בקלות")
SHOWN_DOMAIN = "https://" + shown_rtl("דוגמה") + "." + shown_rtl("קום") + "/" + shown_rtl("נתיב")
SHOWN_EXPLICIT = SITE + shown_rtl("מדריך") + "/"

MARKDOWN = "\n\n".join([
    "# כתובות",
    f"ראו {ENCODED} כאן",
    f"ראו {SLASH} כאן",
    f"ראו {SITE}{quote('קובץ חדש')}/ כאן",
    f"ראו {DOMAIN} כאן",
    f"ראו [{EXPLICIT}]({EXPLICIT}) כאן",
    f"הנה {LONG}",
    f"[{LABEL}]({SITE}label)",
    f"~~{OLD} ישן~~",
    f"==ראו {MARKED} כאן==",
    f"| שם | הסבר | כתובת |\n|---|---|---:|\n| א | {'הסבר ארוך בעברית ' * 6} | {SHORT_CELL} |\n| ב | קצר | {IN_CELL} |",
])
FILE_OID = ObjectId("0123456789abcdef0123ad12")

#: בתצוגת המסמך: הטקסט של הקישור ← השורה שלו על המסך.
DOC_SENTENCES = {
    HEBREW: in_sentence(SHOWN_HEBREW),
    SLASH: in_sentence(SLASH),
    SITE + "קובץ חדש/": in_sentence(SITE + shown_rtl("קובץ חדש") + "/"),
    DOMAIN: in_sentence(SHOWN_DOMAIN),
    EXPLICIT: in_sentence(SHOWN_EXPLICIT),
}

#: הקישור כמו לפני התיקון — עותק שלו בלי הקופסה ובלי החלוקה, באותו מקום בשורה — כפי שהוא נראה.
CONTROL_JS = """([root, text]) => {
  const rowsOf = """ + SHOWN_ROWS_JS + """;
  const a = [...document.querySelector(root).querySelectorAll('a')].find((x) => x.textContent === text);
  const box = a.closest('.url-link') || a;
  const plain = a.cloneNode(false);
  plain.textContent = text;
  box.replaceWith(plain);
  const line = rowsOf(plain.closest('p, .sticky-task-line'));
  plain.replaceWith(box);
  return line;
}"""

#: התווית הרגילה: בלי קופסה, ובאותו סדר כמו אותו טקסט בשורה מימין לשמאל.
LABEL_JS = """([root, text]) => {
  const rowsOf = """ + SHOWN_ROWS_JS + """;
  const a = [...document.querySelector(root).querySelectorAll('a')].find((x) => x.textContent === text);
  const d = document.createElement('div');
  d.dir = 'rtl';
  d.style.cssText = 'position:absolute;top:-2000px;white-space:nowrap';
  d.textContent = text;
  document.body.appendChild(d);
  const reference = rowsOf(d)[0].text;
  d.remove();
  return {shown: rowsOf(a).map((r) => r.text), reference, boxed: !!a.closest('.url-link'), children: a.children.length};
}"""

#: רוחב העמודות של הטבלה, עם הקופסה ובלעדיה (``display: inline``, כמו שהקישור היה).
COLUMNS_JS = """([root]) => {
  const table = document.querySelector(root).querySelector('table');
  const widths = () => [...table.querySelectorAll('th')].map((el) => Math.round(el.getBoundingClientRect().width));
  const boxes = [...table.querySelectorAll('.url-link')];
  const boxed = widths();
  boxes.forEach((b) => { b.style.display = 'inline'; });
  const inline = widths();
  boxes.forEach((b) => { b.style.display = ''; });
  return {boxed, inline, boxes: boxes.length};
}"""

#: האם כל תו של הכתובת שבתוך המרקר יושב על הרקע שלו: אלמנט בשורה מצייר רקע רק מאחורי המלבנים שלו.
MARKER_JS = """([root, text]) => {
  const a = [...document.querySelector(root).querySelectorAll('a')].find((x) => x.textContent === text);
  const painted = [...a.closest('mark').getClientRects()];
  const range = document.createRange();
  range.selectNodeContents(a);
  const glyphs = [...range.getClientRects()].filter((r) => r.width > 1);
  const covers = (r) => painted.some((p) => p.left - 1 <= r.left && r.right <= p.right + 1
    && Math.abs((p.top + p.bottom) / 2 - (r.top + r.bottom) / 2) < r.height / 2);
  return {rows: glyphs.length, covered: glyphs.filter(covers).length};
}"""

#: כמה התאמות ``TextHighlight`` מוצא, והטקסט שהוא סימן. מנקה אחריו.
HITS_JS = """([root, term]) => {
  const el = document.querySelector(root);
  const count = window.TextHighlight.highlightWithin(el, term, {className: 'probe-hit'}).length;
  const text = [...el.querySelectorAll('.probe-hit')].map((x) => x.textContent).join('');
  window.TextHighlight.clearHighlights(el, 'probe-hit');
  return {count, text};
}"""


@pytest.fixture(scope="module")
def site(admin_live_server, chromium_executable):
    with markdown_site(admin_live_server, chromium_executable, FILE_OID, MARKDOWN) as opened_site:
        yield opened_site


@pytest.mark.parametrize("surface", list(ROOTS))
def test_an_address_in_a_document_reads_from_left_to_right(site, surface):
    browser, server = site
    root = ROOTS[surface]
    texts = [*DOC_SENTENCES, LONG, MARKED, OLD, IN_CELL, SHORT_CELL]
    # ``==`` הוא תוסף, ובמסלול הגיבוי של דפדפן הריפו הוא לא מותקן: שם הכתובת בלי מרקר.
    has_marker = surface != "repo_fallback"
    with surface_page(surface, browser, server, FILE_OID, MARKDOWN) as (page, console):
        links = poll(page, URL_STATE_JS, f"{surface}: הכתובות רונדרו", [root, texts])["links"]
        control = {text: page.evaluate(CONTROL_JS, [root, text]) for text in (HEBREW, SLASH)}
        label = page.evaluate(LABEL_JS, [root, LABEL])
        columns = page.evaluate(COLUMNS_JS, [root])
        marker = page.evaluate(MARKER_JS, [root, MARKED]) if has_marker else None
        copied = {text: copied_to_clipboard(page, server.base_url, f"{root} a", text) for text in (*DOC_SENTENCES, LONG)}
        sentence = copied_to_clipboard(page, server.base_url, f"{root} p", f"ראו {HEBREW} כאן")
        struck = {text: struck_through(page, page.locator(f"{root} a", has_text=text)) for text in (OLD, SLASH)}

    for text, line in DOC_SENTENCES.items():
        assert [row["text"] for row in links[text]["line"]] == [line], (text, links[text])
    for text, line in control.items():
        assert [row["text"] for row in line] != [DOC_SENTENCES[text]], f"בקרה: בלי התיקון הסדר חייב לצאת אחר — {line}"
    # הטקסט והיעד לא משתנים, גם כשהכתובת מחולקת לכמה אלמנטים.
    assert links[HEBREW]["href"] == ENCODED
    assert copied == {text: text for text in copied}
    assert sentence == f"ראו {HEBREW} כאן"

    assert_wrapped_from_the_left(links[LONG])
    # גם בעמודה שהוגדרה ``---:``, שהיישור שלה עובר בירושה: השורות נצמדות זו לזו משמאל.
    lefts = [row["left"] for row in links[IN_CELL]["rows"]]
    assert len(lefts) > 1 and max(lefts) - min(lefts) < 1, links[IN_CELL]
    assert columns["boxes"] == 2 and columns["boxed"] == columns["inline"], f"רוחב העמודות השתנה: {columns}"

    assert label == {"shown": [label["reference"]], "reference": label["reference"], "boxed": False, "children": 0}, label
    assert struck == {OLD: True, SLASH: False}, f"קו חוצה: {struck}"
    if marker:
        assert marker["rows"] > 1 and marker["covered"] == marker["rows"], f"המרקר לא צובע את כל הכתובת: {marker}"
    assert not [line for line in console if "rtl-code.js לא נטען" in line], console


def test_the_document_search_finds_text_that_crosses_the_parts_of_an_address(site):
    browser, server = site
    with surface_page("md_preview", browser, server, FILE_OID, MARKDOWN) as (page, _console):
        poll(page, URL_STATE_JS, "הכתובות רונדרו", [ROOTS["md_preview"], [HEBREW]])
        hits = page.evaluate(HITS_JS, [ROOTS["md_preview"], "example.com/תחקור-איך-נבנה/אוט"])
    assert hits == {"count": 1, "text": "example.com/תחקור-איך-נבנה/אוט"}, hits
