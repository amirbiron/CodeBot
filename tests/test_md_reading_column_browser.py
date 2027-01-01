"""עמודת הקריאה בכרומיום: תצוגת המסמך (``md_preview.html``) ומצב הקריאה (``reader_mode.html``).

**מה השתנה, ולמה.** עד דצמבר 2026 תצוגת המסמך נמתחה מקצה לקצה, בריווח ``normal`` של הדפדפן, ובטאבלט הקריאה בה
הייתה פחות נוחה ממצב הקריאה, שמציג עמודה ממוסגרת בריווח מרווח. היום הנייר של תצוגת המסמך הוא עמודה ברוחב של מצב
הקריאה, ממורכזת בכרטיס, ושני העמודים קוראים את הרוחב, את הריווח ואת הריפוד של קוד בשורה מ-``md-reading-tokens.css``.
ונמדד באותה הזדמנות: הקופסאות של קוד בשורה בשתי שורות סמוכות עלו זו על זו (8.4 פיקסלים בתצוגת המסמך, ונגעו במצב
הקריאה), כי ריפוד אנכי על אלמנט שבתוך שורה אינו מגדיל את גובה השורה (CSS 2.2, סעיף 10.6.1).

**מה נבדק:** במסך רחב — הנייר ברוחב שהטוקן קובע, זהה בשני העמודים, ממורכז, ושורת החיפוש נשארת ברוחב המלא; במסך צר
— הנייר בדיוק כמו קודם, חורג ב-``--md-paper-bleed`` מכל צד של הכרטיס; קוד בשורה בלי חפיפה בשני העמודים; אותו ריווח
בשניהם; שינוי בקובץ המשותף מגיע לשניהם (כלומר אין באף אחד מהם עותק משלו); וטבלה ובלוק קוד רחבים נשארים בתוך העמודה.
הבדיקות שמשוות את התצוגה החיה בעמודי העריכה לתצוגת המסמך — ``tests/test_live_preview_paper_browser.py``.

**איך העמודים מוגשים.** שניהם מרונדרים עם ``render_template`` ונתוני דוגמה, בלי מסד, כמו ב-
``tests/test_md_preview_heading_level_browser.py``. התוכן של מצב הקריאה עובר דרך ``_render_markdown_preview``, הרנדרר
של הראוט האמיתי. הסטטיקה מגיעה מ-``test_client`` של Flask, ובקשה לאתר חיצוני נחסמת. מדולג כשאין Chromium.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

from _browser_harness import STILL_GOING_JS, poll  # noqa: E402

HOST = "ck.test"
ORIGIN = f"https://{HOST}"
TOKENS = Path(__file__).resolve().parents[1] / "webapp" / "static" / "css" / "md-reading-tokens.css"
TOKENS_PATH = "/static/css/md-reading-tokens.css"

#: פסקה צפופה בקוד בשורה, שנשברת לכמה שורות בכל רוחב שנמדד; טבלה רחבה; ובלוק קוד עם שורה ארוכה.
MARKDOWN = (
    "# עמודת קריאה\n\n"
    "## קוד בשורה\n\n"
    "פסקה צפופה: "
    + " ואחריו ".join(f"`codekeeper_tool_number_{i}`" for i in range(28))
    + ".\n\n"
    "## טבלה רחבה\n\n"
    "| " + " | ".join(f"עמודה-רחבה-מספר-{i}" for i in range(16)) + " |\n|" + "---|" * 16 + "\n"
    "| " + " | ".join(str(i) for i in range(16)) + " |\n\n"
    "## בלוק קוד\n\n"
    "```python\ndef f(" + ", ".join(f"argument_{i}" for i in range(20)) + "):\n    return None\n```\n"
)

TABLET_LANDSCAPE = {"width": 1280, "height": 800}
TABLET_PORTRAIT = {"width": 800, "height": 1280}
PHONE = {"width": 390, "height": 844}

#: מה שנמדד, באותה צורה בשני העמודים. ``paper`` — הנייר; ``box`` — תיבת התוכן של מי שהנייר יושב בו (בתצוגת המסמך
#: הכרטיס, במצב הקריאה המכל), לבדיקת המירכוז והחריגה. ``stacked`` — זוגות של מקטעי קוד בשורה, בשתי שורות שונות,
#: שחולקים רוחב: בלעדיהם אין מה שיחפוף, ובדיקת החפיפה הייתה עוברת על כלום.
MEASURE_JS = """(kind) => {
  const doc = kind === 'doc';
  const paper = document.querySelector(doc ? '#md-content' : '.reader-content');
  const holder = document.querySelector(doc ? '#mdCard' : '.reader-container');
  const hs = getComputedStyle(holder), hb = holder.getBoundingClientRect(), pb = paper.getBoundingClientRect();
  const boxLeft = hb.left + parseFloat(hs.borderLeftWidth) + parseFloat(hs.paddingLeft);
  const boxRight = hb.right - parseFloat(hs.borderRightWidth) - parseFloat(hs.paddingRight);
  const dense = [...paper.querySelectorAll('p')].sort((a, b) => b.querySelectorAll('code').length - a.querySelectorAll('code').length)[0];
  const ps = getComputedStyle(dense), code = dense.querySelector('code'), cs = getComputedStyle(code);
  const frags = [];
  for (const c of dense.querySelectorAll('code')) for (const r of c.getClientRects()) frags.push(r);
  let stacked = 0, overlap = -Infinity;
  for (const a of frags) for (const b of frags) {
    if (b.top <= a.top + 1) continue;
    if (Math.min(a.right, b.right) - Math.max(a.left, b.left) <= 0) continue;
    stacked++;
    overlap = Math.max(overlap, a.bottom - b.top);
  }
  const table = paper.querySelector('table'), pre = paper.querySelector('pre');
  const rect = (el) => { const r = el.getBoundingClientRect(); return {left: r.left, right: r.right}; };
  const root = getComputedStyle(document.documentElement);
  const se = document.scrollingElement;
  return {
    paper: {left: pb.left, right: pb.right, width: pb.width},
    gapStart: boxRight - pb.right, gapEnd: pb.left - boxLeft, boxWidth: boxRight - boxLeft,
    toolbarWidth: doc ? document.getElementById('md-search').getBoundingClientRect().width : null,
    lines: new Set(frags.map((r) => Math.round(r.top))).size, stacked, overlap,
    lineHeight: parseFloat(ps.lineHeight), fontSize: parseFloat(ps.fontSize),
    codePadTop: parseFloat(cs.paddingTop), codePadStart: parseFloat(cs.paddingInlineStart), codeFont: parseFloat(cs.fontSize),
    rootFont: parseFloat(root.fontSize),
    tokens: {column: root.getPropertyValue('--md-reading-column-max').trim(), lineHeight: root.getPropertyValue('--md-reading-line-height').trim()},
    table: table && {...rect(table), scrolls: table.scrollWidth > table.clientWidth},
    pre: pre && rect(pre.closest('.code-block') || pre),
    overflowX: se.scrollWidth - se.clientWidth,
  };
}"""

READY_JS = """(kind) => {
  if (kind === 'doc' && !document.querySelector('#md-content h2')) return 'not rendered';
  const moving = document.getAnimations().filter(%s).length;
  return moving === 0 || 'animations: ' + moving;
}""" % STILL_GOING_JS


def _override(css: str, values: dict[str, str]) -> str:
    """הקובץ המשותף עם ערכים אחרים. כל החלפה חייבת לתפוס בדיוק פעם אחת — מוטציה שלא הוחלה הייתה עוברת בשקט."""
    for name, value in values.items():
        css, count = re.subn(rf"({re.escape(name)}\s*:\s*)[^;]+;", rf"\g<1>{value};", css)
        assert count == 1, f"{name}: {count} החלפות ב-md-reading-tokens.css"
    return css


def _render_pages(wa) -> dict[str, str]:
    from flask import render_template, session

    user = {"id": 1, "first_name": "x", "username": "x"}
    with wa.app.test_request_context("/md/1"):
        session["user_id"] = 1
        session["user_data"] = user
        doc = render_template(
            "md_preview.html",
            user=user,
            file={"id": "1", "file_name": "doc.md", "language": "markdown"},
            md_code=MARKDOWN,
            bot_username="x",
            can_save_shared=False,
            is_admin=False,
        )
        content, pygments_css = wa._render_markdown_preview(MARKDOWN)
        reader = render_template(
            "reader_mode.html",
            title="doc.md",
            subtitle=None,
            content=content,
            pygments_css=pygments_css,
            back_url=None,
        )
    return {"doc": doc, "reader": reader}


@pytest.fixture(scope="module")
def measure(chromium_executable):
    """``measure(kind, viewport, tokens=None)`` — ``kind`` הוא ``doc`` או ``reader``; ``tokens`` מחליף ערכים בקובץ המשותף."""
    import webapp.app as wa

    def _no_db(*args, **kwargs):
        raise RuntimeError("no database in this test")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(wa, "get_db", _no_db)
        pages = _render_pages(wa)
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

            def run(kind: str, viewport: dict, tokens: dict | None = None) -> dict:
                tokens_css = _override(TOKENS.read_text(encoding="utf-8"), tokens) if tokens else None

                def handle(route):
                    u = urlsplit(route.request.url)
                    if u.hostname != HOST:
                        return route.abort()
                    if u.path == f"/{kind}":
                        return route.fulfill(status=200, body=pages[kind], content_type="text/html; charset=utf-8")
                    if tokens_css is not None and u.path == TOKENS_PATH:
                        return route.fulfill(status=200, body=tokens_css, content_type="text/css")
                    r = client.get(u.path + (f"?{u.query}" if u.query else ""))
                    route.fulfill(
                        status=r.status_code,
                        body=r.data,
                        headers={k: v for k, v in r.headers.items() if k.lower() == "content-type"},
                    )

                ctx = browser.new_context(viewport=viewport, device_scale_factor=1)
                try:
                    ctx.route("**/*", handle)
                    page = ctx.new_page()
                    page.goto(f"{ORIGIN}/{kind}")
                    poll(page, READY_JS, f"{kind}: העמוד מרונדר ואין אנימציה שרצה", kind)
                    return page.evaluate(MEASURE_JS, kind)
                finally:
                    ctx.close()

            try:
                yield run
            finally:
                browser.close()


def test_on_a_wide_screen_the_paper_is_a_centred_column_as_wide_as_in_reader_mode(measure):
    doc, reader = measure("doc", TABLET_LANDSCAPE), measure("reader", TABLET_LANDSCAPE)
    assert doc["tokens"]["column"].endswith("px"), f"--md-reading-column-max לא הוגדר בעמוד: {doc['tokens']}"
    column = float(doc["tokens"]["column"].removesuffix("px"))
    # תנאי מקדים: הכרטיס רחב מהעמודה, אחרת אין כאן מה למרכז.
    assert doc["boxWidth"] > column + 100, doc
    assert abs(doc["paper"]["width"] - column) < 0.6, doc
    assert abs(reader["paper"]["width"] - column) < 0.6, reader
    assert abs(doc["gapStart"] - doc["gapEnd"]) < 0.6 and doc["gapStart"] > 0, doc
    # שורת החיפוש נשארת ברוחב התוכן של הכרטיס, ורחבה מהנייר.
    assert doc["toolbarWidth"] >= doc["boxWidth"] - 1 and doc["toolbarWidth"] > column + 100, doc
    assert doc["overflowX"] == 0, doc


@pytest.mark.parametrize("viewport", [TABLET_PORTRAIT, PHONE], ids=["tablet-portrait", "phone"])
def test_on_a_narrow_screen_the_paper_fills_the_card_as_before(measure, viewport):
    """כמו לפני העמודה: הנייר חורג מעט מתיבת התוכן של הכרטיס, באותה מידה מכל צד. הבדיקה מודדת את הגאומטריה ולא
    קוראת את ``--md-paper-bleed``, כדי שתעבור גם על הקוד שלפני העמודה — שם החריגה ישבה ב-``style`` על האלמנט."""
    doc = measure("doc", viewport)
    assert doc["gapStart"] < 0 and abs(doc["gapStart"] - doc["gapEnd"]) < 0.6, doc
    assert abs(doc["paper"]["width"] - (doc["boxWidth"] - 2 * doc["gapStart"])) < 0.6, doc
    assert doc["overflowX"] == 0, doc


@pytest.mark.parametrize("kind", ["doc", "reader"])
@pytest.mark.parametrize("viewport", [TABLET_PORTRAIT, TABLET_LANDSCAPE], ids=["tablet-portrait", "tablet-landscape"])
def test_inline_code_boxes_on_adjacent_lines_do_not_overlap(measure, kind, viewport):
    m = measure(kind, viewport)
    assert m["lines"] >= 3 and m["stacked"] > 0, m
    assert m["overlap"] <= 0, f"{kind}: קופסאות של קוד בשורה חופפות ב-{m['overlap']:.1f}px — {m}"


def test_both_views_have_the_same_line_spacing_from_the_shared_token(measure):
    doc, reader = measure("doc", TABLET_LANDSCAPE), measure("reader", TABLET_LANDSCAPE)
    assert doc["tokens"]["lineHeight"], f"--md-reading-line-height לא הוגדר בעמוד: {doc['tokens']}"
    factor = float(doc["tokens"]["lineHeight"])
    for m in (doc, reader):
        assert abs(m["lineHeight"] - factor * m["fontSize"]) < 0.1, m
    assert abs(doc["lineHeight"] - reader["lineHeight"]) < 0.1, (doc, reader)


def test_a_change_in_the_shared_file_reaches_both_views(measure):
    """ערכים אחרים בקובץ המשותף בלבד — ושני העמודים זזים אחריהם. עותק מוקלד באחד מהם היה נשאר במקום."""
    values = {
        "--md-reading-column-max": "700px",
        "--md-reading-line-height": "2",
        "--md-inline-code-pad-block": "0.3em",
        "--md-inline-code-pad-inline": "0.5rem",
    }
    for kind in ("doc", "reader"):
        m = measure(kind, TABLET_LANDSCAPE, values)
        assert abs(m["paper"]["width"] - 700) < 0.6, (kind, m)
        assert abs(m["lineHeight"] - 2 * m["fontSize"]) < 0.1, (kind, m)
        assert abs(m["codePadTop"] - 0.3 * m["codeFont"]) < 0.1, (kind, m)
        assert abs(m["codePadStart"] - 0.5 * m["rootFont"]) < 0.1, (kind, m)


@pytest.mark.parametrize("viewport", [TABLET_PORTRAIT, TABLET_LANDSCAPE], ids=["tablet-portrait", "tablet-landscape"])
def test_a_wide_table_and_code_block_stay_inside_the_column(measure, viewport):
    doc = measure("doc", viewport)
    paper = doc["paper"]
    for name in ("table", "pre"):
        box = doc[name]
        assert box["left"] >= paper["left"] - 0.5 and box["right"] <= paper["right"] + 0.5, (name, doc)
    # תנאי מקדים: הטבלה באמת רחבה מהעמודה, כלומר יש כאן מה שהיה יכול לחרוג.
    assert doc["table"]["scrolls"], doc
    assert doc["overflowX"] == 0, doc
