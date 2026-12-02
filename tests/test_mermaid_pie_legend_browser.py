"""המקרא של תרשים עוגה ב-Mermaid: כל תווית מתחילה צמוד לריבוע הצבע שלה ונמשכת ממנו ימינה, בכל משטח — בכרומיום אמיתי.

**הבאג.** Mermaid מצייר כל שורה במקרא כריבוע ברוחב ``LEGEND_RECT_SIZE`` ואחריו ``text`` במרחק ``LEGEND_SPACING`` ממנו,
בלי ``text-anchor``, כלומר עם ברירת המחדל ``start`` (``draw`` ב-``src/diagrams/pie/pieRenderer.ts``; נקרא מול
``mermaid@11.12.0``, הגרסה שהבאנדל בנוי ממנה). בעמוד ``dir="rtl"`` ה-SVG יורש ``direction: rtl``, ובכיוון הזה ``start``
הוא הקצה **הימני** של הטקסט: התווית נתלתה בנקודה שאחרי הריבוע ונמשכה שמאלה — דרסה את הריבוע ונכנסה לתוך העוגה.

**התיקון.** הכלל ``svg[aria-roledescription="pie"] .legend text`` עם ``direction: rtl`` ו-``text-anchor: end``. בכיוון
RTL ‏``end`` הוא הקצה **השמאלי**, ולכן הטקסט נתלה ליד הריבוע ונמשך ימינה, כמו ש-Mermaid תכנן. הכיוון נשאר ``rtl``, ולכן
סדר התווים בתווית לא משתנה (``C++`` מוצג ``++C`` לפני ואחרי). הכלל יושב בגיליון של כל משטח, וההסבר המלא בהערה שמעליו
ב-``webapp/static/css/md-content-layout.css``.

**המשטחים, בעמודים האמיתיים** (``TESTING-PATTERNS.md`` T1), כל אחד עם הגיליון שלו:

- ``document`` — תצוגת המסמך (``md_preview.html``, מרונדר ב-``render_template`` בלי מסד, כמו ב-
  ``tests/test_mermaid_label_wrap_browser.py``): ``md-content-layout.css``.
- ``editor`` — התצוגה החיה בעורך הציבורי (``/markdown-editor`` דרך ``test_client``): ``md-content-layout.css``, דרך
  ``_live_preview_styles.html``, שגם עמוד העריכה ועמוד ההעלאה טוענים.
- ``export`` — הקובץ שיורד מ"הורד HTML" בעורך, כשהוא נפתח לבד ובלי רשת (כמו ב-
  ``tests/test_markdown_editor_export_browser.py``): ``export/_editor_export_styles.css``. אותו שלד משמש גם את הייצוא
  של המחוברים ואת שני עמודי קישור השיתוף (``_render_browser_export_skeleton`` ב-``services/styled_export_service.py``).
- ``repo`` — התצוגה בדפדפן הריפו, מול הוובאפ האמיתי עם API מזויף (כמו ב-``tests/test_markdown_preview_css_browser.py``):
  ``markdown-preview.css``.
- ``editor-ltr`` — העורך הציבורי כשהעמוד ``dir="ltr"``: הכלל קובע את הכיוון בעצמו, ולכן גם שם התווית נמשכת ימינה
  מהריבוע (``BY-STACK/hebrew-source.md`` H7 — מדידה בשתי הפריסות). סדר התווים לא נבדק שם: הכלל קובע ``rtl``, ובעמוד
  LTR תווית כמו ``C++`` מוצגת ``++C``. אין היום עמוד כזה.

**מה נמדד.** לכל תווית במקרא: הקופסה של הטקסט מול הקופסה של הריבוע שלה, מול העיגול של העוגה ומול ה-SVG — בפיקסלי
מסך, אחרי שהדפדפן צייר. הרווח שמותר בין הריבוע לטקסט נגזר מהתרשים עצמו (``LEGEND_SPACING`` כפול קנה המידה של ה-SVG),
ולא מוקלד.

**מה לא נבדק:** ספארי ופיירפוקס (יש כאן רק כרומיום; לפי הקוד של WebKit ו-Gecko גם שם ``start`` ו-``end`` מתהפכים
לפי ``direction``, כמו במפרט של SVG 2 — ההפניות בהערה שליד הכלל), עמוד העריכה ועמוד ההעלאה (אותו partial כמו העורך
הציבורי), ועמודי קישור השיתוף (אותו שלד כמו הקובץ המיוצא). ומצב הקריאה אינו משטח כאן: נמדד בדצמבר 2026 שהוא לא מצייר
תרשימי Mermaid בכלל — ``_render_markdown_preview`` מרנדר את הבלוק בלי ``language-mermaid``, והסקריפט של
``reader_mode.html`` מחפש בדיוק את המחלקה הזו — ולכן אין בו מקרא לתקן.

מדולג כשאין Chromium (וב-CI אין: ראו ``docs/testing.rst``). ``tests/test_mermaid_pie_legend_rule.py`` רץ ב-CI: הוא
מוודא שהכלל נמצא בכל אחד מהגיליונות, ושהבאנדל עדיין מצייר את המקרא כמו שהכלל מניח.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import poll

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

from _styled_export_harness import open_file  # noqa: E402

HOST = "ck.test"
ORIGIN = f"http://{HOST}"
TABLET = {"width": 1280, "height": 900}
FORWARDED_HEADERS = ("content-type", "content-security-policy", "etag", "cache-control")

#: שלוש העוגות: תוויות באנגלית (העוגה מטקסט ההדגמה של העורך), בעברית — כולל תווית שנגמרת בנקודה — ומעורבות.
PIES = {
    "שפות תכנות פופולריות": ["Python", "JavaScript", "TypeScript", "Go", "Rust"],
    "שפות תכנות": ["פייתון", "ג׳אווהסקריפט", "אחר."],
    "תוויות מעורבות": ["Python (פייתון)", "C++", "גו (Go)"],
}
_VALUES = {
    "שפות תכנות פופולריות": [35, 30, 15, 10, 10],
    "שפות תכנות": [35, 30, 35],
    "תוויות מעורבות": [40, 30, 30],
}
MARKDOWN = "\n".join(
    "```mermaid\n"
    + f"pie title {title}\n"
    + "".join(f'    "{label}" : {value}\n' for label, value in zip(labels, _VALUES[title]))
    + "```\n"
    for title, labels in PIES.items()
)
LABEL_COUNT = sum(len(labels) for labels in PIES.values())

#: ``LEGEND_SPACING`` ב-``draw`` של ``pieRenderer.ts`` (``mermaid@11.12.0``) — הרווח בין הריבוע לטקסט, ביחידות של
#: התרשים.
#: ``tests/test_mermaid_pie_legend_rule.py`` מוודא שזה הערך שבבאנדל.
LEGEND_SPACING = 4

#: שגיאת עיגול של הציור, בפיקסלי CSS. התווית שדרסה את הריבוע לפני התיקון התחילה 39 עד 49 פיקסלים משמאל לקצה שלו.
#: הקופסה של ``text`` מתחילה בדיוק בנקודת העיגון: אחרי התיקון הרווח יצא ``LEGEND_SPACING`` כפול קנה המידה, בסטייה של
#: פחות מ-0.05 פיקסל בכל המשטחים (נמדד ב-2.12.2026, בכרומיום 1243, בטסט הזה).
TOLERANCE_PX = 0.5

SURFACES = ("document", "editor", "export", "repo", "editor-ltr")
RTL_SURFACES = tuple(s for s in SURFACES if s != "editor-ltr")

#: כל עוגה בעמוד: הכותרת, קנה המידה של ה-SVG, הכיוון שהוא קיבל, הקופסאות של ה-SVG ושל העיגול, ולכל שורה במקרא — הטקסט,
#: הקופסה שלו והקופסה של הריבוע, העיגון והכיוון המחושבים (בקרה בלבד), ומיקום כל תו (ביחידות של התרשים) לבדיקת הסדר.
MEASURE_JS = """() => Array.from(document.querySelectorAll('svg[aria-roledescription="pie"]')).map((svg) => {
  const box = (el) => {
    const r = el.getBoundingClientRect();
    return { left: r.left, right: r.right, top: r.top, bottom: r.bottom };
  };
  const vb = svg.viewBox && svg.viewBox.baseVal;
  const svgBox = box(svg);
  const title = svg.querySelector('.pieTitleText');
  return {
    title: title ? title.textContent : null,
    scale: vb && vb.width ? (svgBox.right - svgBox.left) / vb.width : null,
    direction: getComputedStyle(svg).direction,
    svg: svgBox,
    pie: box(svg.querySelector('.pieOuterCircle')),
    items: Array.from(svg.querySelectorAll('g.legend')).map((g) => {
      const text = g.querySelector('text');
      const chars = [];
      for (let i = 0; i < text.getNumberOfChars(); i++) chars.push(text.getExtentOfChar(i).x);
      const cs = getComputedStyle(text);
      return { label: text.textContent, square: box(g.querySelector('rect')), text: box(text),
               anchor: cs.textAnchor, direction: cs.direction, charX: chars };
    }),
  };
})"""

#: עד שכל שורות המקרא של שלוש העוגות צוירו.
DRAWN_JS = """(count) => document.querySelectorAll('svg[aria-roledescription="pie"] g.legend text').length >= count"""


def _render_pages(wa) -> dict[str, str]:
    """תצוגת המסמך, מרונדרת מהתבנית האמיתית בלי מסד."""
    from flask import render_template, session

    user = {"id": 1, "first_name": "x", "username": "x"}
    with wa.app.test_request_context("/md/1"):
        session["user_id"] = 1
        session["user_data"] = user
        document = render_template(
            "md_preview.html",
            user=user,
            file={"id": "1", "file_name": "pies.md", "language": "markdown"},
            md_code=MARKDOWN,
            bot_username="x",
            can_save_shared=False,
            is_admin=False,
        )
    return {"/md": document}


class _Surfaces:
    """דפדפן אחד לכל המודול. כל משטח נמדד פעם אחת, בהקשר משלו, בפעם הראשונה שטסט מבקש אותו."""

    def __init__(self, request, browser, wa, pages, tmp: Path):
        self.request = request
        self.browser = browser
        self.wa = wa
        self.pages = pages
        self.tmp = tmp
        self.results: dict[str, list] = {}

    def get(self, surface: str) -> list:
        if surface not in self.results:
            self.results[surface] = getattr(self, "_" + surface.replace("-", "_"))()
        return self.results[surface]

    # --- הגשה -----------------------------------------------------------------

    def _context(self, **kwargs):
        client = self.wa.app.test_client()
        client.environ_base["HTTP_X_FORWARDED_FOR"] = "203.0.113.77"
        ctx = self.browser.new_context(viewport=TABLET, locale="he-IL", **kwargs)

        def handle(route):
            u = urlsplit(route.request.url)
            if u.hostname != HOST:
                return route.abort()
            if u.path in self.pages:
                return route.fulfill(status=200, body=self.pages[u.path], content_type="text/html; charset=utf-8")
            r = client.open(
                u.path + (f"?{u.query}" if u.query else ""),
                method=route.request.method,
                data=route.request.post_data_buffer,
                headers={"Content-Type": route.request.headers.get("content-type", "")},
            )
            route.fulfill(
                status=r.status_code,
                body=r.data,
                headers={k: v for k, v in r.headers.items() if k.lower() in FORWARDED_HEADERS},
            )

        ctx.route("**/*", handle)
        return ctx

    def _measure(self, page) -> list:
        poll(page, DRAWN_JS, f"כל {LABEL_COUNT} שורות המקרא צוירו", LABEL_COUNT)
        return page.evaluate(MEASURE_JS)

    def _open_editor(self, ctx, *, ltr: bool = False):
        page = ctx.new_page()
        page.goto(f"{ORIGIN}/markdown-editor")
        poll(page, "() => !!(window.editorManager && window.editorManager.cmInstance)", "העורך עלה")
        poll(
            page,
            "() => document.querySelector('[data-preview-status]').dataset.state === 'ready'",
            "התצוגה החיה מוכנה",
        )
        if ltr:
            page.evaluate("() => { document.documentElement.dir = 'ltr'; }")
        page.evaluate(
            "(t) => { const v = window.editorManager.cmInstance;"
            " v.dispatch({changes: {from: 0, to: v.state.doc.length, insert: t}}); }",
            MARKDOWN,
        )
        return page

    # --- המשטחים --------------------------------------------------------------

    def _document(self):
        ctx = self._context()
        try:
            page = ctx.new_page()
            page.goto(f"{ORIGIN}/md")
            return self._measure(page)
        finally:
            ctx.close()

    def _editor(self):
        ctx = self._context()
        try:
            return self._measure(self._open_editor(ctx))
        finally:
            ctx.close()

    def _editor_ltr(self):
        ctx = self._context()
        try:
            return self._measure(self._open_editor(ctx, ltr=True))
        finally:
            ctx.close()

    def _export(self):
        ctx = self._context(accept_downloads=True)
        try:
            page = self._open_editor(ctx)
            # התרשימים בתצוגה צוירו — הטקסט כבר במנוע, והייצוא מרנדר אותו מחדש לקובץ
            poll(page, DRAWN_JS, "העוגות צוירו בתצוגה לפני הייצוא", LABEL_COUNT)
            if page.get_attribute("[data-md-editor-export-toggle]", "aria-expanded") != "true":
                page.click("[data-md-editor-export-toggle]")
            page.check("input[name=mdEditorExportTheme][value=pen-paper-coffee]")
            with page.expect_download(timeout=60000) as info:
                page.click("[data-md-editor-export-action=download]")
            path = self.tmp / "pies.html"
            info.value.save_as(path)
        finally:
            ctx.close()
        file_ctx, file_page, attempts, dialogs = open_file((self.browser, self.wa.app), path)
        try:
            result = self._measure(file_page)
        finally:
            file_ctx.close()
        assert attempts == [] and dialogs == [], (attempts, dialogs)
        return result

    def _repo(self):
        server = self.request.getfixturevalue("admin_live_server")
        ctx = self.browser.new_context(viewport=TABLET, locale="he-IL")
        try:
            ctx.add_cookies([{"name": "session", "value": server.session_cookie, "domain": "127.0.0.1", "path": "/"}])
            ctx.add_init_script("try{localStorage.setItem('repo-browser-markdown-preview','true');}catch(e){}")
            page = ctx.new_page()
            page.route("**/*", _repo_api)
            page.goto(f"{server.base_url}/repo/#file={REPO_MD_PATH}", wait_until="load")
            return self._measure(page)
        finally:
            ctx.close()


#: הריפו שהעמוד מרנדר כשאין לו ריפו אחר (``DEFAULT_REPO_NAME`` ב-``webapp/routes/repo_browser.py``), והקובץ שנפתח בו.
REPO = "CodeBot"
REPO_MD_PATH = "docs/pies.md"


def _repo_api(route) -> None:
    """ה-API של דפדפן הריפו מזויף, כמו ב-``tests/test_markdown_preview_css_browser.py``; כל השאר עובר לוובאפ האמיתי."""
    url = urlsplit(route.request.url)
    if url.hostname != "127.0.0.1":
        return route.abort()
    path = unquote(url.path)
    body = None
    if path == f"/repo/api/file/{REPO_MD_PATH}":
        body = {"content": MARKDOWN, "language": "markdown", "path": REPO_MD_PATH}
    elif path == "/repo/api/tree":
        body = [{"name": REPO_MD_PATH.rsplit("/", 1)[-1], "path": REPO_MD_PATH, "type": "file"}]
    elif path == "/repo/api/repos":
        body = {"success": True, "repos": [{"repo_name": REPO}], "current": REPO, "current_source": "default"}
    elif path.startswith("/repo/api/"):
        body = {"success": True, "types": []}
    elif path.startswith("/api/sticky-notes/"):
        body = {"ok": True, "notes": []}
    if body is None:
        return route.continue_()
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


@pytest.fixture(scope="module")
def surfaces(request, chromium_executable, tmp_path_factory):
    import webapp.app as wa

    def _no_db(*args, **kwargs):
        raise RuntimeError("no database in this test")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(wa, "get_db", _no_db)
        pages = _render_pages(wa)
        with sync_playwright() as pw:
            try:
                browser = (
                    pw.chromium.launch(executable_path=chromium_executable)
                    if chromium_executable
                    else pw.chromium.launch()
                )
            except Exception as exc:  # כשל חולף בהרמה, אחרי שהשער כבר אמר שיש דפדפן
                pytest.skip(f"Chromium לא עלה: {exc}")
            try:
                yield _Surfaces(request, browser, wa, pages, tmp_path_factory.mktemp("pie-legend"))
            finally:
                browser.close()


def _pies(surfaces, surface: str) -> dict[str, dict]:
    """העוגות של המשטח לפי הכותרת. עוגה חסרה, או מקרא בלי כל התוויות שלו, הם כישלון ולא דילוג."""
    by_title = {pie["title"]: pie for pie in surfaces.get(surface)}
    for title, labels in PIES.items():
        assert title in by_title, f"{surface}: אין עוגה בשם {title!r} — {sorted(by_title)}"
        assert [i["label"] for i in by_title[title]["items"]] == labels, (surface, by_title[title]["items"])
    return {title: by_title[title] for title in PIES}


@pytest.mark.parametrize("surface", SURFACES)
def test_the_pies_are_drawn_in_the_direction_of_the_page(surfaces, surface):
    """בקרה: שלוש העוגות צוירו עם כל התוויות, ו-SVG קיבל את הכיוון של העמוד. בלי RTL הבאג לא היה משתחזר כאן."""
    expected = "ltr" if surface == "editor-ltr" else "rtl"
    for title, pie in _pies(surfaces, surface).items():
        assert pie["direction"] == expected, (surface, title, pie["direction"])
        assert pie["scale"] and pie["scale"] > 0, (surface, title, pie["scale"])


@pytest.mark.parametrize("surface", SURFACES)
def test_each_label_starts_right_after_its_colour_square(surfaces, surface):
    """הקצה השמאלי של כל תווית נמצא במרחק שקבע Mermaid מהקצה הימני של הריבוע שלה: לא עליו, ולא רחוק ממנו.

    לפני התיקון, בעמוד RTL, הקצה **הימני** של התווית ישב בנקודה הזו, והתווית כולה כיסתה את הריבוע ומה שמשמאלו.
    """
    for title, pie in _pies(surfaces, surface).items():
        expected = LEGEND_SPACING * pie["scale"]
        for item in pie["items"]:
            gap = item["text"]["left"] - item["square"]["right"]
            assert abs(gap - expected) <= TOLERANCE_PX, (
                f"{surface} / {title} / {item['label']!r}: הטקסט מתחיל {gap:.1f}px מהקצה הימני של הריבוע "
                f"(צפוי {expected:.1f}, בסטייה של עד {TOLERANCE_PX}) — {item}"
            )


@pytest.mark.parametrize("surface", SURFACES)
def test_no_label_reaches_into_the_pie(surfaces, surface):
    """אף תווית לא נכנסת לעיגול. "JavaScript" ו-"Python (פייתון)" ארוכות מספיק כדי להגיע אליו כשהן נמשכות שמאלה."""
    for title, pie in _pies(surfaces, surface).items():
        for item in pie["items"]:
            assert item["text"]["left"] >= pie["pie"]["right"] - TOLERANCE_PX, (surface, title, item, pie["pie"])


@pytest.mark.parametrize("surface", SURFACES)
def test_every_label_stays_inside_the_diagram(surfaces, surface):
    """התווית לא חורגת מימין ל-SVG. Mermaid מחשב את רוחב התרשים לפי התווית הארוכה ביותר, כשהיא נמשכת ימינה."""
    for title, pie in _pies(surfaces, surface).items():
        for item in pie["items"]:
            assert item["text"]["right"] <= pie["svg"]["right"] + TOLERANCE_PX, (surface, title, item, pie["svg"])


@pytest.mark.parametrize("surface", RTL_SURFACES)
def test_the_characters_of_a_label_keep_their_order(surfaces, surface):
    """הכלל משנה רק את המקום של התווית, לא את סדר התווים בה: ``C++`` מוצג ``++C``, לפני התיקון ואחריו.

    הכיוון של הטקסט נשאר ``rtl`` כמו בשאר העמוד, ולכן אלגוריתם הכיווניות מסדר את התווים כמו קודם. ובתווית עברית
    האות הראשונה היא הימנית.
    """
    pies = _pies(surfaces, surface)
    by_label = {item["label"]: item for pie in pies.values() for item in pie["items"]}
    c_plus_plus = by_label["C++"]["charX"]
    assert c_plus_plus[0] > max(c_plus_plus[1:]), (surface, "C++", c_plus_plus)
    hebrew = by_label["פייתון"]["charX"]
    assert hebrew == sorted(hebrew, reverse=True), (surface, "פייתון", hebrew)
