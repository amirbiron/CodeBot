"""הערות ומחרוזות בעברית בתוך בלוק קוד **בפתק** — בכרומיום אמיתי, בעמודים האמיתיים: לוח, ופתק ריפו ליד מסמך.

**הבאג.** הערה בעברית עם מילה באנגלית, בתוך בלוק קוד בפתק, הוצגה בסדר הפוך: כל שורת קוד היא פסקה משמאל לימין, והקטעים
העבריים שמשני צידי המילה סודרו לפיה. בתצוגת המסמך זה תוקן בנובמבר 2026 (``tests/test_rtl_code_tokens_browser.py``, ושם
המדידה וההסבר שלה), והפתק קיבל את אותו תיקון בנפרד: הוא לא צובע קוד, ולכן ``code_tokens.bundle.js`` מוצא בו את ההערות
והמחרוזות, ו-``isolateHebrewInRows`` ב-``sticky-md-render.js`` עוטף אותן.

**ריצת הבקרה** היא אותו עמוד כש-``code_tokens.bundle.js`` לא נטען: היא מראה את הבאג, וגם שהפתק מוצג אז כולו.

ה-DOM שהמנוע בונה נבדק ב-node (``tests/sticky-notes-target.test.js``), וזה מה שרץ ב-CI. התצוגה בתוך Claude —
``tests/test_mcp_note_view_browser.py``; תגובה בשרשור — ``tests/test_note_threads_browser.py``. ספארי ופיירפוקס לא נבדקו.

מדולג כשאין Chromium (וב-CI אין: ראו ``docs/testing.rst``).
"""

from __future__ import annotations

import contextlib

import pytest

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import STILL_GOING_JS, poll

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from test_note_menu_pages_browser import board_note, board_page  # noqa: E402
from test_repo_notes_browser import LANDSCAPE, FakeRepoApi, repo_note, repo_page  # noqa: E402
from test_rtl_code_tokens_browser import FIXED, KEPT, MEASURE_JS, MERGED_LINE, RTL_BLOCK, SAMPLES, WRAPPED  # noqa: E402

BUNDLE = "**/static/js/code_tokens.bundle.js*"
BOARD_NOTE = '#boardSurface .sticky-note[data-note-id="n1"]'
ROWS = ".sticky-md-pre"


def _fenced(samples) -> str:
    return "\n\n".join(f"```{lang}\n{code}\n```" for lang, code in samples)


def _settled(page):
    """הפתק רונדר, ואנימציית הכניסה שלו נגמרה — באמצע שלה הוא עוד זז הצידה."""
    page.wait_for_selector(f"{BOARD_NOTE} {ROWS}", timeout=20000)
    poll(page, f"() => !document.getAnimations().some({STILL_GOING_JS})", "הפתק במקום")


@contextlib.contextmanager
def _board(server, executable, content):
    """לוח אמיתי עם פתק רחב אחד."""
    note = {**board_note("n1", y=20), "content": content, "position": {"x": 20, "y": 20}, "size": {"width": 1000, "height": 640}}
    with board_page(server, executable, [note]) as page:
        _settled(page)
        yield page


def _reload_without_the_bundle(page):
    """ריצת הבקרה: אותו עמוד, כשהקובץ לא מגיע."""
    page.route(BUNDLE, lambda route: route.abort())
    page.reload(wait_until="load")
    _settled(page)
    assert page.evaluate("() => typeof window.CodeTokens") == "undefined"


def test_hebrew_in_a_code_line_of_a_note_reads_right_to_left(admin_live_server, chromium_executable):
    """כל ביטוי עברי בהערה או במחרוזת נקרא כמו פסקה עברית, שלד השורה נשאר משמאל לימין בסדר הלוגי, והקצה השמאלי של אף
    שורה לא זז. אותן דוגמאות, אותה מדידה ואותה תוצאה כמו בתצוגות המסמך."""
    args = [BOARD_NOTE, FIXED + KEPT, WRAPPED, ROWS]
    with _board(admin_live_server, chromium_executable, _fenced(SAMPLES)) as page:
        after = page.evaluate(MEASURE_JS, args)
        _reload_without_the_bundle(page)
        before = page.evaluate(MEASURE_JS, args)

    for m in before["needles"] + after["needles"]:
        assert m["found"], f"לא נמצא {m['needle']!r}"
    assert before["wrapped"] == [], "בריצת הבקרה נוצרו עטיפות"
    still = [m["needle"] for m in before["needles"] if m["needle"] in FIXED and m["hebrew"]]
    assert still == [], f"בבקרה נקראו כעברית כבר בלי הקובץ — הביטוי לא בודק כלום: {still}"
    merged = [ln for ln in before["lines"] if ln["text"] == MERGED_LINE]
    assert merged and not merged[0]["ordered"], f"בבקרה השלד של השורה הממוזגת מסודר: {merged}"

    assert after["wrapped"] == WRAPPED, after["wrapped"]
    assert after["bidi"] == {"unicodeBidi": "isolate", "direction": "rtl"}, after["bidi"]
    assert [m for m in after["needles"] if not m["hebrew"]] == []
    assert [ln["text"] for ln in after["lines"] if not ln["ordered"]] == []
    assert [ln["text"] for ln in before["lines"]] == [ln["text"] for ln in after["lines"]]
    moved = [(b["text"], b["edge"], a["edge"]) for b, a in zip(before["lines"], after["lines"])
             if b["edge"] is not None and abs(b["edge"] - a["edge"]) > 1]
    assert moved == [], f"הקצה השמאלי של שורות זז: {moved}"


#: בלוקים שבהם קל להיפרד מהמסמך: שם שפה עם תוספת או בלי היכרות, קטע שנחתך באמצע docstring — והשני נגמר בגרש —
#: בלוק עברי עם הערה בדוגמת קוד שבתוכו, ועברית ב-HTML שאינה בהערה או במחרוזת.
EDGE_BLOCKS = [
    ("python,", "# הערה עם id בעברית"),
    ("js{1,3}", "x(); // הערה עם id בעברית"),
    ("c++", "// הערה עם id בעברית"),
    ("mylang", "// הערה עם id בעברית"),
    ("", "const first = 1; const second = 2; // הערה עם id"),
    ("python", 'def f():\n    """למה כך? כי ה-API איטי\n    שורה שנייה עם hast בעברית'),
    ("python", '"""פתיחה עם id "וציטוט בעברית"'),
    ("python", "    למה כך? כי ה-API איטי\n    # הערה עם id בעברית"),
    ("html", "<p>שלום עם id בעברית</p>\n<script>\n// הערה עם hast בעברית\n</script>"),
    ("", RTL_BLOCK),
]

#: לכל בלוק: הטקסט, והקטעים העטופים במיקומים שלהם בתוכו. ``rows`` — השורות הן אלמנטים (פתק), ולא טקסט אחד (מסמך).
WRAPS_JS = """([blocks, rows]) => [...document.querySelectorAll(blocks)].map((block) => {
  let text = '';
  const wraps = [];
  const read = (node) => {
    if (node.nodeType === 3) { text += node.data; return; }
    const start = text.length;
    node.childNodes.forEach(read);
    if (node.matches('span[dir="rtl"]')) wraps.push([start, text.length, text.slice(start)]);
  };
  if (!rows) read(block);
  else [...block.querySelectorAll(rows)].forEach((row) => { read(row); text += '\\n'; });
  return {text, wraps};
})"""


def test_a_note_wraps_exactly_what_the_document_wraps(admin_live_server, chromium_executable):
    """אותו Markdown, באותו עמוד: במסמך שבדפדפן הריפו, ובפתק שעליו. בכל בלוק אותם קטעים עטופים, באותם מיקומים."""
    samples = SAMPLES + EDGE_BLOCKS
    content = _fenced(samples)
    path = "docs/code.md"
    note = {**repo_note("r1", y=20, path=path), "content": content, "size": {"width": 620, "height": 620}}
    api = FakeRepoApi(path, "# מסמך\n\n" + content + "\n", notes=[note])
    with repo_page(admin_live_server, chromium_executable, api, LANDSCAPE, md_preview=True) as (page, _touch):
        poll(page, """(count) => {
          const done = [...document.querySelectorAll('#markdown-preview-content pre code')].filter((c) => c.dataset.highlighted === 'yes');
          return {ok: done.length === count && !!document.querySelector('.sticky-note[data-note-id="r1"] .sticky-md-pre'), done: done.length};
        }""", "המסמך נצבע והפתק רונדר", len(samples))
        document = page.evaluate(WRAPS_JS, ["#markdown-preview-content pre code", None])
        shown = page.evaluate(WRAPS_JS, ['.sticky-note[data-note-id="r1"] .sticky-md-code-body', ROWS])

    assert [b["text"] for b in document] == [code + "\n" for _lang, code in samples], "בקרה: אלה הבלוקים, לפי הסדר"
    for (lang, code), theirs, ours in zip(samples, document, shown, strict=True):
        assert ours == theirs, (lang, code)
    wrapped = [len(b["wraps"]) for b in document]
    # בקרה: במסמך עצמו, אילו מבלוקי הקצה נעטפים.
    assert wrapped[len(SAMPLES):] == [1, 1, 1, 0, 0, 2, 1, 1, 1, 0], wrapped


LINE = '<div id="md-content"><!-- כאן נכנס ה-HTML ש-markdown-it מייצר --></div>'
SEARCH_JS = """(root) => {
  const note = document.querySelector(root);
  const hits = [...note.querySelectorAll('.sticky-note-search-hit')];
  return {ok: hits.length > 0, text: hits.map((h) => h.textContent).join(''), count: note.querySelector('.sticky-note-search-count').textContent,
          insideWrap: hits.map((h) => !!h.closest('span[dir="rtl"]'))};
}"""


def test_search_and_tap_work_across_the_wrapper(admin_live_server, chromium_executable):
    """חיפוש בתוך הפתק מוצא ביטוי שמתחיל לפני העטיפה ונגמר בתוכה, והעטיפה נשארת אחרי שהחיפוש נסגר. לחיצה על הטקסט העטוף
    נכנסת לעריכה בתחילת השורה שלו, כמו לחיצה על כל שורה."""
    content = f"לפני\n```html\n<p>x</p>\n{LINE}\n```\nאחרי"
    wraps = ["#boardSurface .sticky-md-code-body", ROWS]
    with _board(admin_live_server, chromium_executable, content) as page:
        before = page.evaluate(WRAPS_JS, wraps)
        page.tap(f"{BOARD_NOTE} .sticky-note-search-btn")
        page.fill(f"{BOARD_NOTE} .sticky-note-search-input", "-- כאן נכנס")
        hit = poll(page, SEARCH_JS, "הביטוי סומן", BOARD_NOTE)
        page.press(f"{BOARD_NOTE} .sticky-note-search-input", "Escape")
        poll(page, "(root) => !document.querySelector(root + ' .sticky-note-search-hit')", "החיפוש נסגר", BOARD_NOTE)
        after = page.evaluate(WRAPS_JS, wraps)
        page.locator(f'{BOARD_NOTE} {ROWS} span[dir="rtl"]').tap()
        caret = poll(page, """(root) => {
          const box = document.querySelector(root + ' .sticky-note-content');
          return {ok: document.activeElement === box, at: box.selectionStart};
        }""", "הפתק נכנס לעריכה", BOARD_NOTE)

    assert before[0]["wraps"] and before[0]["wraps"][0][2] == "כאן נכנס ה-HTML ש-markdown-it מייצר", before
    assert hit["text"] == "-- כאן נכנס" and hit["insideWrap"] == [False, True], hit
    assert after == before
    assert caret["at"] == content.index(LINE), caret
