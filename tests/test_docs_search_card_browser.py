"""כרטיסי החיפוש בתיעוד — בכרומיום אמיתי, בעמוד ``/files`` האמיתי.

**מה נבדק.** אדמין בוחר "תיעוד", מחפש, ומקבל לכל סעיף כרטיס מימין לשמאל, שבתוכו הסעיף מרונדר
כמו בתצוגת ה-Markdown של דפדפן הריפו: הערה (``::: note``) ותרשים Mermaid, דרך
``MarkdownLiveRenderer`` והבאנדל שהטוען המשותף מביא. סביב זה: קובץ המקור בראש הכרטיס, הקישור
לאתר, ההעתקה כמארקדאון, הקיפול של סעיף ארוך — כפתור שמראה את המצב שהסעיף בו, וחזרה לכרטיס אחרי
כיווץ — שורת המצב, ההודעה כשהאינדקס לא זמין, ושומר הרצף — תשובה של חיפוש ישן שמגיעה אחרונה לא
דורסת את החדש.

**מה מזויף.** רק התשובה של ``POST /api/search/docs``, דרך ``page.route``: היא נבדקת לבד ב-
``tests/test_docs_search_service.py``, וכאן נבדק מה הדפדפן עושה איתה. השאר אמיתי — התבנית,
ה-CSS, ה-JS, הבאנדל, וה-CSP של העמוד. בקשות לכל מארח אחר נקטעות (``open_admin_page``).

מדולג כשאין Chromium, וגם כשאין מונגו אמיתי: ``/files`` מריץ צינורות ``aggregate`` שהדמה של המסד
אינה מכירה, כמו ב-``tests/test_card_preview_copy_browser.py``.
"""

from __future__ import annotations

import contextlib
import json
import re
import time
from urllib.parse import urlsplit

import pytest

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import WAIT_S, open_admin_page, png_bytes, poll

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import Error as PlaywrightError  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

TABLET = {"width": 1280, "height": 800}
#: מסך נמוך, שהכרטיס המכווץ של ``LONG_SECTION`` גבוה ממנו (הטסטים שמשתמשים בו בודקים את זה).
SHORT_SCREEN = {"width": 1280, "height": 560}
COMMIT = "990a666b" + "0" * 32

#: סעיף ארוך מהגובה המקופל, עם הערה, תרשים, כותרת שחוזרת גם בסעיף השני, וקוד.
LONG_SECTION = "\n".join(
    [
        "החיפוש בעמוד הקבצים מחפש בתוכן הקבצים שלך.",
        "",
        "::: note",
        "הערה עם **הדגשה** ו-`קוד`.",
        ":::",
        "",
        "## דוגמה",
        "",
        "```mermaid",
        "flowchart TD",
        "  A[שאלה] --> B{אינדקס}",
        "  B --> C[סעיפים]",
        "```",
        "",
        "```python",
        "def search(query):",
        "    return run(query)",
        "```",
        "",
    ]
    + [f"שורה {i} בסעיף הארוך, כדי שיהיה מה לקפל." for i in range(1, 41)]
)
SHORT_SECTION = "## דוגמה\n\nסעיף קצר."

RESULTS = [
    {
        "section_id": "webapp/global-search.html#global-search-types",
        "title": "סוגי החיפוש",
        "breadcrumb": ["חיפוש גלובלי", "סוגי החיפוש"],
        "page_title": "חיפוש גלובלי",
        "page_path": "webapp/global-search.html",
        "source_path": "docs/webapp/global-search.rst",
        "anchor": "global-search-types",
        "url": "https://amirbiron.github.io/CodeBot/webapp/global-search.html#global-search-types",
        "markdown": LONG_SECTION,
        "score": 0.8312,
    },
    {
        "section_id": "webapp/global-search.html#docs-index",
        "title": "אינדקס התיעוד",
        "breadcrumb": ["חיפוש גלובלי", "אינדקס התיעוד"],
        "page_title": "חיפוש גלובלי",
        "page_path": "webapp/global-search.html",
        "source_path": "docs/webapp/global-search.rst",
        "anchor": "docs-index",
        "url": "https://amirbiron.github.io/CodeBot/webapp/global-search.html#docs-index",
        "markdown": SHORT_SECTION,
        "score": 0.71,
    },
]


def ok_response(results=RESULTS, *, commit=COMMIT, complete=True) -> dict:
    return {"ok": True, "results": results, "source_commit": commit, "index_complete": complete}


class DocsApi:
    """התשובות של ``/api/search/docs``, לפי הסדר. ``None`` במקום תשובה — הבקשה נשארת באוויר
    עד ש-``release`` נקרא, כמו שרת שעוד מטמיע את השאלה."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests: list[dict] = []
        self.held: list = []
        #: כל בקשה של העמוד לנתיב תחת ``/api/search/``, לפי הסדר — גם לנתיבים שאינם מזויפים כאן.
        self.searched: list[str] = []

    def record(self, request):
        path = urlsplit(request.url).path
        if path.startswith("/api/search/"):
            self.searched.append(path)

    def handle(self, route):
        self.requests.append(json.loads(route.request.post_data or "{}"))
        answer = self.answers.pop(0)
        if answer is None:
            self.held.append(route)
            return
        status, body = answer
        route.fulfill(status=status, content_type="application/json", body=json.dumps(body))

    def release(self, status, body):
        self.held.pop(0).fulfill(status=status, content_type="application/json", body=json.dumps(body))


@contextlib.contextmanager
def files_page(server, executable, api: DocsApi, viewport=TABLET):
    """עמוד הקבצים של האדמין עם הלוח מאושר — **המקום היחיד שמרים דפדפן כאן**."""
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=executable) if executable else pw.chromium.launch()
        except PlaywrightError as exc:  # pragma: no cover - תלוי בסביבה
            pytest.skip(f"אין Chromium זמין: {exc}")
        try:
            page, _touch = open_admin_page(browser, server, "/files", viewport=viewport)
            page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=server.base_url)
            # נרשם אחרי הראוט הכללי של ``open_admin_page``, ולכן גובר עליו בכתובת הזו.
            page.route(re.compile(r".*/api/search/docs$"), api.handle)
            page.on("request", api.record)
            yield page
        finally:
            browser.close()


def search_docs(page, query: str) -> None:
    page.select_option("#searchType", "docs")
    page.fill("#globalSearchInput", query)
    page.click("#searchBtn")


#: הכרטיסים מרונדרים עד הסוף: כל הכרטיסים, התרשים של הראשון כבר SVG, וגוף הכרטיס האחרון —
#: שמרונדר אחרון — כבר לא ריק.
RENDERED_JS = """(count) => {
  const cards = document.querySelectorAll('[data-testid="docs-result"]');
  const svg = cards.length ? cards[0].querySelectorAll('.mermaid-diagram svg').length : 0;
  const last = cards.length ? cards[cards.length - 1].querySelector('[data-docs-body]').childElementCount : 0;
  return {ok: cards.length === count && svg === 1 && last > 0, cards: cards.length, svg, last};
}"""


def wait_rendered(page, cards: int = 2) -> None:
    poll(page, RENDERED_JS, f"{cards} כרטיסים, התרשים בראשון כבר מרונדר והאחרון כבר מלא", cards)


def test_a_section_is_rendered_in_its_card_right_to_left_like_in_the_repo_browser(
        admin_live_server, chromium_executable, wired_mongo):
    api = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, api) as page:
        search_docs(page, "איך מחפשים בתיעוד")
        wait_rendered(page)
        card = page.evaluate("""() => {
          const card = document.querySelector('[data-testid="docs-result"]');
          const body = card.querySelector('.markdown-preview-content');
          const link = card.querySelector('a[target="_blank"]');
          const file = card.querySelector('.docs-result-file span');
          return {
            direction: getComputedStyle(card).direction,
            bodyDirection: getComputedStyle(body).direction,
            surface: !!body.closest('.markdown-preview-container'),
            admonition: !!body.querySelector('.admonition.admonition-note .admonition-title'),
            diagram: !!body.querySelector('.mermaid-diagram svg'),
            highlighted: !!body.querySelector('pre code.hljs'),
            file: file && file.textContent,
            fileDirection: file && getComputedStyle(file).direction,
            // הנתיב מתחיל מימין, כמו שאר השורות בראש הכרטיס.
            fileFromRight: file && (card.querySelector('.docs-result-heading').getBoundingClientRect().right
                                    - file.getBoundingClientRect().right),
            trail: card.querySelector('.docs-result-trail').textContent,
            title: card.querySelector('.docs-result-title').textContent,
            href: link && link.getAttribute('href'),
            rel: link && link.getAttribute('rel'),
          };
        }""")
        # החיפוש הסתיים כולו, ורק אז בודקים לאן נשלח: נפילה לחיפוש בקבצים הייתה יוצאת אחרי הכרטיסים.
        poll(page, "() => !document.getElementById('searchBtn').disabled", "החיפוש הסתיים")
        assert api.requests == [{"query": "איך מחפשים בתיעוד"}]
        # ההצעות להשלמה נשלחות בזמן ההקלדה, לכל סוג חיפוש, ואינן חיפוש.
        searches = [path for path in api.searched if path != "/api/search/suggestions"]
        assert searches == ["/api/search/docs"], api.searched

    assert card["direction"] == "rtl" and card["bodyDirection"] == "rtl", card
    assert card["surface"], "הסעיף אינו על המשטח של תצוגת ה-Markdown"
    assert card["admonition"] and card["diagram"] and card["highlighted"], card
    assert (card["file"], card["fileDirection"]) == (RESULTS[0]["source_path"], "ltr"), card
    assert abs(card["fileFromRight"]) < 1, card
    assert (card["trail"], card["title"]) == ("חיפוש גלובלי", "סוגי החיפוש"), card
    assert card["href"] == RESULTS[0]["url"]
    assert "noopener" in card["rel"].split(), card["rel"]


def test_the_status_line_names_the_indexed_commit_and_links_to_the_index_page(
        admin_live_server, chromium_executable, wired_mongo):
    api = DocsApi((200, ok_response(complete=False)))
    with files_page(admin_live_server, chromium_executable, api) as page:
        search_docs(page, "אינדקס")
        wait_rendered(page)
        status = page.evaluate("""() => {
          const el = document.querySelector('[data-testid="docs-search-status"]');
          const link = el.querySelector('a');
          return {text: el.textContent, warning: el.classList.contains('alert-warning'),
                  href: link && link.getAttribute('href'),
                  adminUrl: document.querySelector('#searchType option[value="docs"]').dataset.adminUrl};
        }""")

    assert COMMIT[:7] in status["text"], status
    assert status["warning"] and "לא מעודכן" in status["text"], status
    assert status["href"] == status["adminUrl"] == "/admin/docs-index", status


def test_copy_puts_the_whole_section_markdown_on_the_clipboard(admin_live_server, chromium_executable, wired_mongo):
    api = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, api) as page:
        search_docs(page, "העתקה")
        wait_rendered(page)
        page.click('[data-testid="docs-result"] [data-docs-copy]')
        poll(page, "() => document.querySelector('[data-docs-copy]').textContent.includes('הועתק')",
             "הכפתור אישר העתקה")
        copied = page.evaluate("() => navigator.clipboard.readText()")

    assert copied == LONG_SECTION.strip()


def test_a_long_section_is_collapsed_until_asked_and_a_short_one_is_not(
        admin_live_server, chromium_executable, wired_mongo):
    api = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, api) as page:
        search_docs(page, "קיפול")
        wait_rendered(page)
        state_js = """() => Array.from(document.querySelectorAll('[data-testid="docs-result"]')).map((card) => {
          const clip = card.querySelector('[data-rendered-clip]');
          const button = card.querySelector('[data-rendered-expand]');
          return {collapsed: clip.classList.contains('is-collapsed'), cut: clip.scrollHeight > clip.clientHeight,
                  button: !button.hidden, expanded: button.getAttribute('aria-expanded')};
        })"""
        before = page.evaluate(state_js)
        page.click('[data-testid="docs-result"] [data-rendered-expand]')
        after = page.evaluate(state_js)

    long_card, short_card = before
    assert long_card == {"collapsed": True, "cut": True, "button": True, "expanded": "false"}, long_card
    assert short_card["collapsed"] is False and short_card["button"] is False, short_card
    assert after[0]["collapsed"] is False and after[0]["cut"] is False and after[0]["expanded"] == "true", after[0]


#: סעיף קצר עם תמונה מאתר אחר (``img.test``). לפני שהתמונה נטענת הסעיף נכנס בחלון המקופל.
IMAGE_URL = "https://img.test/docs/diagram.png"
IMAGE_SECTION = f"סעיף קצר עם תרשים.\n\n![תרשים]({IMAGE_URL})\n"

#: הקיפול של הכרטיס הראשון, מרגע שהתמונה שבו כבר בעמוד.
CLIP_WITH_IMAGE_JS = """() => {
  const card = document.querySelector('[data-testid="docs-result"]');
  const clip = card && card.querySelector('[data-rendered-clip]');
  const img = clip && clip.querySelector('img');
  if (!img) return 'no <img> yet';
  return {ok: true, collapsed: clip.classList.contains('is-collapsed'),
          button: !card.querySelector('[data-rendered-expand]').hidden,
          cut: clip.scrollHeight > clip.clientHeight, loaded: img.complete && img.naturalWidth > 0};
}"""


@pytest.mark.parametrize(
    "image_height, folded",
    [(800, True), (40, False)],
    ids=["taller-than-the-card", "fits-in-the-card"],
)
def test_a_short_section_is_measured_again_when_its_image_loads(
        admin_live_server, chromium_executable, wired_mongo, image_height, folded):
    """הסעיף נמדד כשהוא מרונדר, ותמונה מקבלת גובה רק כשהיא נטענת — אחרי המדידה. עד התיקון לא הייתה מדידה
    נוספת, וסעיף קצר עם תמונה גבוהה נשאר פתוח לכל גובהה, בלי קיפול ובלי כפתור. הבקשה לתמונה מוחזקת עד אחרי
    המדידה הראשונה, כדי שהסדר יהיה זה של רשת איטית ולא מקרה. וכשהתמונה נכנסת בחלון, הסעיף נשאר פתוח."""
    held = []
    api = DocsApi((200, ok_response([dict(RESULTS[1], markdown=IMAGE_SECTION)])))
    with files_page(admin_live_server, chromium_executable, api) as page:
        # נרשם אחרי הראוט הכללי של ``open_admin_page``, שקוטע כל מארח אחר, ולכן גובר עליו בכתובת הזו.
        page.route(IMAGE_URL, held.append)
        search_docs(page, "תרשים")
        before = poll(page, CLIP_WITH_IMAGE_JS, "הסעיף מרונדר והתמונה בתוכו")
        deadline = time.monotonic() + WAIT_S
        while not held and time.monotonic() < deadline:
            page.wait_for_timeout(100)
        assert held, "הבקשה לתמונה לא יצאה (ה-CSP של העמוד חוסם אותה?)"
        held[0].fulfill(status=200, body=png_bytes(400, image_height), headers={"Content-Type": "image/png"})
        after = poll(
            page,
            f"() => {{ const s = ({CLIP_WITH_IMAGE_JS})(); return s.loaded ? s : 'image still loading'; }}",
            "התמונה נטענה",
        )
        if folded:
            after = poll(
                page,
                f"() => {{ const s = ({CLIP_WITH_IMAGE_JS})(); return s.button ? s : 'no expand button yet'; }}",
                "הכרטיס התקפל אחרי שהתמונה נטענה",
            )

    assert (before["collapsed"], before["button"], before["loaded"]) == (False, False, False), before
    assert (after["collapsed"], after["button"], after["cut"]) == (folded, folded, folded), after


#: מה שכפתור ההרחבה של הכרטיס הראשון מראה, לצד המצב של הסעיף עצמו.
EXPAND_BUTTON_JS = """() => {
  const card = document.querySelector('[data-testid="docs-result"]');
  const button = card.querySelector('[data-rendered-expand]');
  const icon = button.querySelector('i');
  return {collapsed: card.querySelector('[data-rendered-clip]').classList.contains('is-collapsed'),
          expanded: button.getAttribute('aria-expanded'), icon: icon && icon.className,
          text: button.textContent.trim()};
}"""


#: איפה הכרטיס הראשון ביחס למסך, ומיקום הגלילה של העמוד — ``body`` ולא החלון (Issue #3534).
CARD_ON_SCREEN_JS = """() => {
  const rect = document.querySelector('[data-testid="docs-result"]').getBoundingClientRect();
  return {ok: rect.top >= 0 && rect.bottom <= window.innerHeight, top: rect.top, bottom: rect.bottom,
          screen: window.innerHeight, scrollTop: document.body.scrollTop};
}"""

#: מיקום הגלילה זהה בכמה דגימות רצופות — גלילה חלקה שהתחילה, למשל לראש התוצאות, כבר הסתיימה.
SCROLL_SETTLED_JS = """async () => {
  const samples = [];
  for (let i = 0; i < 5; i += 1) {
    samples.push(document.body.scrollTop);
    await new Promise((resolve) => requestAnimationFrame(resolve));
  }
  return {ok: samples.every((value) => value === samples[0]), samples};
}"""


@pytest.mark.parametrize("viewport", [TABLET, SHORT_SCREEN], ids=["tablet", "short-screen"])
def test_the_expand_button_shows_the_state_of_the_section_both_ways(
        admin_live_server, chromium_executable, wired_mongo, viewport):
    """הטקסט, האייקון ו-``aria-expanded`` מתחלפים יחד, בהרחבה ובכיווץ. עד התיקון הלחיצה החליפה רק את
    הטקסט ואת ``aria-expanded``, והאייקון נשאר של הרחבה גם כשהסעיף פתוח. וההרחבה לא גוללת: הסעיף
    נפתח כלפי מטה, והגלילה שייכת רק לכיווץ — גם במסך נמוך, שבו ראש הכרטיס המכווץ כבר מעל המסך
    כשמגיעים לכפתור."""
    api = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, api, viewport=viewport) as page:
        search_docs(page, "הרחבה")
        wait_rendered(page)
        button = page.locator('[data-testid="docs-result"] [data-rendered-expand]').first
        button.scroll_into_view_if_needed()
        poll(page, SCROLL_SETTLED_JS, "הגלילה אל הכפתור הסתיימה")
        states = [page.evaluate(EXPAND_BUTTON_JS)]
        before_expand = page.evaluate(CARD_ON_SCREEN_JS)
        button.click()
        states.append(page.evaluate(EXPAND_BUTTON_JS))
        scroll_after_expand = page.evaluate(CARD_ON_SCREEN_JS)["scrollTop"]
        button.click()
        states.append(page.evaluate(EXPAND_BUTTON_JS))

    collapsed = {"collapsed": True, "expanded": "false", "icon": "fas fa-up-right-and-down-left-from-center",
                 "text": "הצג את כל הסעיף"}
    expanded = {"collapsed": False, "expanded": "true", "icon": "fas fa-down-left-and-up-right-to-center",
                "text": "כווץ את הסעיף"}
    assert states == [collapsed, expanded, collapsed], states
    assert scroll_after_expand == before_expand["scrollTop"], (before_expand, scroll_after_expand)
    # המקרה שכל גודל מסך מייצג: בטאבלט ראש הכרטיס על המסך כשלוחצים, ובמסך הנמוך הוא כבר מעליו.
    assert (before_expand["top"] >= 0) == (viewport is TABLET), before_expand


#: ראש הכרטיס הראשון בראש המסך.
CARD_AT_TOP_JS = """() => {
  const rect = document.querySelector('[data-testid="docs-result"]').getBoundingClientRect();
  return {ok: Math.abs(rect.top) < 1, top: rect.top, bottom: rect.bottom, screen: window.innerHeight};
}"""


@pytest.mark.parametrize("viewport", [TABLET, SHORT_SCREEN], ids=["tablet", "short-screen"])
def test_collapsing_brings_the_top_of_the_card_back_on_screen(
        admin_live_server, chromium_executable, wired_mongo, viewport):
    """כפתור הכיווץ בתחתית הסעיף הפתוח, ולכן מגיעים אליו בגלילה. עד התיקון הסעיף התקצר מעל הכפתור
    והגלילה זזה רק בחלק מהקיצור, כך שהכרטיס כולו נשאר מעל המסך, ועל המסך היה תוכן אחר. עכשיו המסך
    חוזר לראש הכרטיס. במסך נמוך הכרטיס המכווץ גבוה מהמסך, וגם אז הראש — קובץ המקור והכותרת — הוא
    שחוזר, ולא התחתית (שם ``block: 'nearest'`` היה חותך את הראש)."""
    api = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, api, viewport=viewport) as page:
        search_docs(page, "כיווץ")
        wait_rendered(page)
        button = page.locator('[data-testid="docs-result"] [data-rendered-expand]').first
        button.click()
        button.scroll_into_view_if_needed()
        poll(page, SCROLL_SETTLED_JS, "הגלילה אל הכפתור הסתיימה")
        before = page.evaluate(CARD_ON_SCREEN_JS)
        button.click()
        after = poll(page, CARD_AT_TOP_JS, "ראש הכרטיס המכווץ בראש המסך")

    # התנאי שבלעדיו הטסט לא בודק כלום: ליד הכפתור, ראש הכרטיס הפתוח כבר מעל המסך.
    assert before["top"] < 0, before
    # והמקרה שכל גודל מסך מייצג: בטאבלט הכרטיס המכווץ נכנס במסך, ובמסך הנמוך הוא גבוה ממנו.
    fits = after["bottom"] - after["top"] <= after["screen"]
    assert fits == (viewport is TABLET), after


def test_collapsing_a_card_that_is_all_on_screen_does_not_scroll(admin_live_server, chromium_executable, wired_mongo):
    """כרטיס פתוח שכולו על המסך נשאר במקומו כשמכווצים אותו: הגלילה רק כשראש הכרטיס מעל המסך, ו-``start``
    בלי התנאי היה מקפיץ אותו לראש המסך בלי סיבה. המסך גבוה כדי שהסעיף הפתוח ייכנס בו, ויש מספיק
    כרטיסים מתחתיו כדי שהעמוד יוכל לגלול — אחרת גם קפיצה לא הייתה זזה, והטסט לא היה מבחין."""
    others = [dict(RESULTS[1], section_id=f"webapp/x.html#more-{n}", anchor=f"more-{n}", title=f"עוד סעיף {n}")
              for n in range(6)]
    api = DocsApi((200, ok_response(RESULTS + others)))
    with files_page(admin_live_server, chromium_executable, api, viewport={"width": 1280, "height": 2400}) as page:
        search_docs(page, "כיווץ במקום")
        wait_rendered(page, cards=2 + len(others))
        poll(page, SCROLL_SETTLED_JS, "הגלילה לראש התוצאות הסתיימה")
        page.click('[data-testid="docs-result"] [data-rendered-expand]')
        before = poll(page, CARD_ON_SCREEN_JS, "הכרטיס הפתוח כולו על המסך")
        page.click('[data-testid="docs-result"] [data-rendered-expand]')
        poll(page, SCROLL_SETTLED_JS, "אין גלילה באוויר")
        after = page.evaluate(CARD_ON_SCREEN_JS)
        room = page.evaluate("() => document.body.scrollHeight - document.body.clientHeight - document.body.scrollTop")

    # שני התנאים שבלעדיהם הטסט לא מבחין: הכרטיס לא בראש המסך, והעמוד יכול לגלול עד שיהיה שם.
    assert before["top"] > 10 and room >= before["top"], (before, room)
    assert (after["top"], after["scrollTop"]) == (before["top"], before["scrollTop"]), (before, after)


def test_the_file_name_is_shown_as_text_and_not_as_markup(admin_live_server, chromium_executable, wired_mongo):
    """הנתיב מגיע מהמסד ונכנס לכרטיס כטקסט (``escapeHtml``), כמו שמות קבצים בכל הממשק (``docs/security.rst``)."""
    hostile = 'docs/<img src="x" onerror="window.__docsPathRan = 1">.rst'
    api = DocsApi((200, ok_response([dict(RESULTS[0], source_path=hostile), RESULTS[1]])))
    with files_page(admin_live_server, chromium_executable, api) as page:
        search_docs(page, "נתיב")
        wait_rendered(page)
        shown = page.evaluate("""() => {
          const line = document.querySelector('[data-testid="docs-result"] .docs-result-file');
          return line ? {text: line.textContent, images: line.querySelectorAll('img').length,
                         ran: window.__docsPathRan === 1} : null;
        }""")

    assert shown == {"text": hostile, "images": 0, "ran": False}, shown


def test_ids_inside_a_card_do_not_collide_with_another_card(admin_live_server, chromium_executable, wired_mongo):
    """שני הסעיפים מכילים "## דוגמה". בלי הקידומת היו שני אלמנטים עם אותו ``id`` בעמוד."""
    api = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, api) as page:
        search_docs(page, "מזהים")
        wait_rendered(page)
        ids = page.evaluate("""() => Array.from(document.querySelectorAll('[data-testid="docs-result"] h2'))
          .map((h) => {
            const anchor = h.querySelector('a.header-anchor');
            return [h.id, anchor ? anchor.getAttribute('href') : null];
          })""")

    assert len(ids) == 2 and ids[0][0] != ids[1][0], ids
    for heading_id, anchor_href in ids:
        assert anchor_href in (None, "#" + heading_id), (heading_id, anchor_href)


def test_the_bundle_comes_from_the_loader_folder_with_the_page_version(
        admin_live_server, chromium_executable, wired_mongo):
    """``markdown-deps.js`` נטען עם ``defer``, ובכל זאת ``document.currentScript`` מצביע עליו.

    הבדיקה העצמאית של הטוען (``tests/markdown-deps.test.js``) מדמה את ``currentScript``. כאן הוא
    אמיתי: הבאנדל התבקש מאותה תיקייה ועם אותו ``?v=`` כמו התגית בעמוד.
    """
    api = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, api) as page:
        search_docs(page, "באנדל")
        wait_rendered(page)
        srcs = page.evaluate("""() => ({
          loader: document.querySelector('script[src*="/js/markdown-deps.js"]').src,
          bundles: Array.from(document.querySelectorAll('script[src*="md_preview.bundle.js"]')).map((s) => s.src),
        })""")

    loader = urlsplit(srcs["loader"])
    assert loader.query.startswith("v=") and len(srcs["bundles"]) == 1, srcs
    bundle = urlsplit(srcs["bundles"][0])
    assert bundle.path == loader.path.replace("markdown-deps.js", "md_preview.bundle.js"), srcs
    assert bundle.query == loader.query, srcs


def test_an_older_search_that_answers_last_does_not_replace_the_newer_one(
        admin_live_server, chromium_executable, wired_mongo):
    """החיפוש הראשון נתקע אצל השרת, השני עונה מיד, ורק אז הראשון חוזר.

    בלי שומר הרצף, מי שעונה אחרון נכתב אחרון — והשאלה הישנה הייתה מוצגת מתחת לחדשה. וגם
    הכפתור: החיפוש השני התחיל כשהכפתור כבר הראה "מחפש...", ובלי השמירה של המצב במנוחה הוא היה
    מחזיר את "מחפש..." לתמיד.
    """
    older = [dict(RESULTS[1], title="מהחיפוש הישן", breadcrumb=["ישן", "מהחיפוש הישן"])]
    api = DocsApi(None, (200, ok_response()))
    with files_page(admin_live_server, chromium_executable, api) as page:
        search_docs(page, "ישן")
        poll(page, "() => document.getElementById('searchBtn').disabled", "החיפוש הראשון באוויר")
        page.fill("#globalSearchInput", "חדש")
        page.press("#globalSearchInput", "Enter")
        wait_rendered(page)
        with page.expect_event("requestfinished", lambda request: "/api/search/docs" in request.url):
            api.release(200, ok_response(older))
        # התשובה הישנה כבר אצל הדף. כמה סבבים של לולאת האירועים, כדי שה-JS יספיק לטפל בה.
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            final = page.evaluate("""() => ({
              status: document.querySelector('[data-testid="docs-search-status"]').textContent,
              titles: Array.from(document.querySelectorAll('.docs-result-title')).map((t) => t.textContent),
              button: document.getElementById('searchBtn').textContent.trim(),
              disabled: document.getElementById('searchBtn').disabled,
            })""")
            assert "חדש" in final["status"] and "מהחיפוש הישן" not in final["titles"], final
            time.sleep(0.1)

    assert [r["query"] for r in api.requests] == ["ישן", "חדש"]
    assert final["titles"] == ["סוגי החיפוש", "אינדקס התיעוד"], final
    assert (final["button"], final["disabled"]) == ("חפש", False), final


def test_an_unavailable_index_says_why_and_links_to_the_index_page(
        admin_live_server, chromium_executable, wired_mongo):
    body = {"ok": False, "error": "index_unavailable", "reason": "vector_index_missing"}
    api = DocsApi((503, body))
    with files_page(admin_live_server, chromium_executable, api) as page:
        search_docs(page, "אין אינדקס")
        problem = poll(page, """() => {
          const el = document.querySelector('[data-testid="docs-search-problem"]');
          if (!el) return {ok: false};
          const link = el.querySelector('a');
          return {ok: true, text: el.textContent, href: link && link.getAttribute('href'),
                  cards: document.querySelectorAll('[data-testid="docs-result"]').length};
        }""", "הודעה על אינדקס שאינו זמין")

    assert "לא קיים" in problem["text"] and "vector_index_missing" in problem["text"], problem
    assert problem["href"] == "/admin/docs-index" and problem["cards"] == 0, problem


def test_choosing_docs_disables_the_filters_it_ignores(admin_live_server, chromium_executable, wired_mongo):
    """הסעיפים המובילים, בלי עמודים, מיון או שפות: פקד שנבחר בלי השפעה היה נראה כאילו השפיע."""
    api = DocsApi()
    filters_js = """() => ['resultsPerPage', 'sortOrder', 'languageFilterBtn']
      .map((id) => document.getElementById(id).disabled)"""
    with files_page(admin_live_server, chromium_executable, api) as page:
        page.select_option("#searchType", "docs")
        with_docs = page.evaluate(filters_js)
        page.select_option("#searchType", "content")
        with_content = page.evaluate(filters_js)
        page.select_option("#searchType", "docs")
        page.evaluate("() => clearSearch()")
        after_clear = page.evaluate(filters_js)

    assert with_docs == [True, True, True], with_docs
    assert with_content == [False, False, False], with_content
    assert after_clear == [False, False, False], after_clear


# ---------------------------------------------------------------------------
# "חלץ" מעל הכרטיסים
# ---------------------------------------------------------------------------

#: ההגדרות של "חלץ", כמו ב-Render. השרת של ``admin_live_server`` רץ בתהליך הזה, והתבנית קוראת אותן בכל רינדור.
EXTRACT_ENV = {
    "DOCS_EXTRACT_API_KEY": "extract-key-123",
    "DOCS_EXTRACT_BASE_URL": "https://llm.example.test/v1/",
    "DOCS_EXTRACT_MODEL": "extract-model",
}

#: מה שהכפתור מציג כשאינו רץ, ובזמן ריצה (``DOCS_EXTRACT_IDLE_HTML`` ו-``DOCS_EXTRACT_RUNNING_HTML``
#: ב-``global_search.js``, מ-``utils/agent-ui.js``).
EXTRACT_LABEL = "בקשו מהסוכן לחלץ"
RUNNING_LABEL = "מחלץ"

#: תשובה של "נמצא": הקטע במארקדאון, והסעיף השני בצורה של כרטיס, בלי המארקדאון שלו.
FOUND = {
    "ok": True,
    "found": True,
    "quote": "**סעיף קצר** עם התשובה.",
    "section": {key: value for key, value in RESULTS[1].items() if key not in ("markdown", "score")},
}

#: כשל שאולי יעבור, כמו שהשרת עונה עליו: ``retry`` אמת (``NO_RETRY_CODES`` ב-``services/docs_extract_service.py``).
RETRYABLE_FAILURE = (429, {"ok": False, "error": "extract_quota", "retry": True})

#: מה שמוצג מעל הכרטיסים: הכפתור, מצבו, והתוצאה — ואיפה הם ביחס לכרטיס הראשון.
EXTRACT_STATE_JS = """() => {
  const bar = document.querySelector('[data-testid="docs-extract"]');
  if (!bar) return {bar: false};
  const button = bar.querySelector('[data-docs-extract]');
  const card = document.querySelector('[data-testid="docs-result"]');
  const found = bar.querySelector('[data-testid="docs-extract-found"]');
  const link = found && found.querySelector('a[target="_blank"]');
  return {
    bar: true,
    above: !!card && bar.getBoundingClientRect().bottom <= card.getBoundingClientRect().top,
    button: button && button.textContent.trim(),
    disabled: !!button && button.getAttribute('aria-disabled') === 'true',
    running: !!button && button.classList.contains('is-running'),
    found: !!found,
    strong: found ? (found.querySelector('[data-docs-extract-body] strong') || {}).textContent || null : null,
    title: found ? found.querySelector('.docs-result-title').textContent : null,
    trail: found ? (found.querySelector('.docs-result-trail') || {}).textContent || null : null,
    href: link && link.getAttribute('href'),
    rel: link && link.getAttribute('rel'),
    notFound: (bar.querySelector('[data-testid="docs-extract-not-found"]') || {}).textContent || null,
    problem: (bar.querySelector('[data-testid="docs-extract-problem"]') || {}).textContent || null,
  };
}"""


@pytest.fixture
def extract_env(monkeypatch):
    for name, value in EXTRACT_ENV.items():
        monkeypatch.setenv(name, value)


def until(state_js: str, field: str, waiting: str) -> str:
    """ביטוי ל-``poll``: המצב של ``state_js`` כשהשדה ``field`` אמת, ואחרת ``waiting``."""
    return f"() => {{ const s = ({state_js})(); return s.{field} ? {{ok: true, ...s}} : {waiting!r}; }}"


@contextlib.contextmanager
def extract_page(server, executable, search_api: DocsApi, extract_api: DocsApi):
    """עמוד הקבצים, עם תשובות מזויפות גם ל-``/api/search/docs/extract`` — הן נבדקות לבד ב-
    ``tests/test_docs_extract_service.py``, וכאן נבדק מה הדפדפן עושה איתן."""
    with files_page(server, executable, search_api) as page:
        page.route(re.compile(r".*/api/search/docs/extract$"), extract_api.handle)
        yield page


def test_extract_sits_above_the_cards_is_disabled_while_it_runs_and_shows_the_quote_with_its_link(
        admin_live_server, chromium_executable, wired_mongo, extract_env):
    search, extract = DocsApi((200, ok_response())), DocsApi(None)
    with extract_page(admin_live_server, chromium_executable, search, extract) as page:
        search_docs(page, "איך מחלצים")
        wait_rendered(page)
        before = page.evaluate(EXTRACT_STATE_JS)
        page.click('[data-docs-extract]')
        running = poll(page, until(EXTRACT_STATE_JS, "running", "not running yet"), "החילוץ רץ")
        extract.release(200, FOUND)
        after = poll(page, until(EXTRACT_STATE_JS, "strong", "no quote yet"), "הקטע מרונדר")

    assert (before["bar"], before["above"], before["button"], before["disabled"]) == (
        True, True, EXTRACT_LABEL, False), before
    assert (running["disabled"], running["button"]) == (True, RUNNING_LABEL), running
    assert extract.requests == [{"query": "איך מחלצים", "section_ids": [r["section_id"] for r in RESULTS]}]
    assert (after["strong"], after["title"], after["trail"]) == ("סעיף קצר", "אינדקס התיעוד", "חיפוש גלובלי"), after
    assert after["href"] == RESULTS[1]["url"] and "noopener" in after["rel"].split(), after
    # אחרי תשובה הכפתור יורד, והתשובה נשארת מעל הכרטיסים.
    assert (after["button"], after["above"]) == (None, True), after


@pytest.mark.parametrize("complete", [True, False], ids=["complete-index", "partial-index"])
def test_not_found_says_so_and_mentions_a_partial_index(
        admin_live_server, chromium_executable, wired_mongo, extract_env, complete):
    search, extract = DocsApi((200, ok_response(complete=complete))), DocsApi((200, {"ok": True, "found": False}))
    with extract_page(admin_live_server, chromium_executable, search, extract) as page:
        search_docs(page, "לא קיים")
        wait_rendered(page)
        page.click('[data-docs-extract]')
        state = poll(page, until(EXTRACT_STATE_JS, "notFound", "no answer yet"), "תשובת לא נמצא")

    assert "לא נמצא" in state["notFound"] and not state["found"], state
    assert ("ייתכן שחסרים" in state["notFound"]) is (not complete), state
    assert state["button"] is None, state


def test_a_failed_extract_names_the_code_and_what_is_missing(
        admin_live_server, chromium_executable, wired_mongo, extract_env):
    """הגדרות פגומות: ההודעה נוקבת בקוד ובמה שחסר, והכפתור יורד — ניסיון חוזר ייכשל באותו אופן (``retry`` שקר)."""
    body = {"ok": False, "error": "extract_misconfigured", "detail": "DOCS_EXTRACT_MODEL לא מוגדר", "retry": False}
    search, extract = DocsApi((200, ok_response())), DocsApi((503, body))
    with extract_page(admin_live_server, chromium_executable, search, extract) as page:
        search_docs(page, "הגדרות")
        wait_rendered(page)
        page.click('[data-docs-extract]')
        state = poll(page, until(EXTRACT_STATE_JS, "problem", "no answer yet"), "הודעת כשל")

    assert "extract_misconfigured" in state["problem"] and "DOCS_EXTRACT_MODEL" in state["problem"], state
    assert state["button"] is None, state


def test_a_new_search_removes_the_extract_at_once_and_a_late_extract_answer_is_not_shown(
        admin_live_server, chromium_executable, wired_mongo, extract_env):
    """החילוץ נתקע אצל השרת, ובינתיים מתחיל חיפוש חדש — שגם הוא מחכה. הכפתור ותוצאת החילוץ יורדים מיד, ולא
    כשהחיפוש החדש עונה. ואז החילוץ הישן חוזר: הוא לא מוצג, גם לא אחרי שהחיפוש החדש מציג כפתור משלו."""
    search, extract = DocsApi((200, ok_response()), None), DocsApi(None)
    with extract_page(admin_live_server, chromium_executable, search, extract) as page:
        search_docs(page, "ישן")
        wait_rendered(page)
        page.click('[data-docs-extract]')
        poll(page, until(EXTRACT_STATE_JS, "running", "not running yet"), "החילוץ רץ")
        page.fill("#globalSearchInput", "חדש")
        page.press("#globalSearchInput", "Enter")
        gone = poll(page, f"() => {{ const s = ({EXTRACT_STATE_JS})(); return s.bar ? 'still there' : {{ok: true}}; }}",
                    "הכפתור ירד עם תחילת החיפוש החדש")
        with page.expect_event("requestfinished", lambda request: request.url.endswith("/api/search/docs/extract")):
            extract.release(200, FOUND)
        search.release(200, ok_response())
        wait_rendered(page)
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            final = page.evaluate(EXTRACT_STATE_JS)
            assert final["bar"] and not final["found"] and not final["running"], final
            time.sleep(0.1)

    assert gone == {"ok": True}
    assert [r["query"] for r in search.requests] == ["ישן", "חדש"]
    assert (final["button"], final["disabled"]) == (EXTRACT_LABEL, False), final


def test_without_extract_settings_there_is_no_extract_button(admin_live_server, chromium_executable, wired_mongo,
                                                             monkeypatch):
    for name in EXTRACT_ENV:
        monkeypatch.delenv(name, raising=False)
    search = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, search) as page:
        search_docs(page, "בלי הגדרות")
        wait_rendered(page)
        state = page.evaluate(EXTRACT_STATE_JS)

    assert state == {"bar": False}


def test_a_search_without_results_has_no_extract_button(admin_live_server, chromium_executable, wired_mongo,
                                                        extract_env):
    search = DocsApi((200, ok_response([])))
    with files_page(admin_live_server, chromium_executable, search) as page:
        search_docs(page, "כלום")
        poll(page, "() => !!document.querySelector('[data-testid=\"docs-search-status\"]')", "שורת המצב")
        state = page.evaluate(EXTRACT_STATE_JS)

    assert state == {"bar": False}


# ---------------------------------------------------------------------------
# המראה והתנועה של "בקשו מהסוכן לחלץ"
# ---------------------------------------------------------------------------

#: "לוחות פתקים" בשורת הקטגוריות של אותו עמוד — הכפתור שהמראה נלקח ממנו.
BOARDS_BUTTON = '.categories-section a[href="/boards"]'

#: מה שרואים בכפתור: צבעים, גבול, פינות, גודל הטקסט והריפוד, הרווח לאייקון, והאייקון — גודלו, ושהוא לפני הטקסט.
LOOK_FN = """(el) => { const cs = getComputedStyle(el); const icon = el.querySelector('svg');
  const text = Array.from(el.childNodes).find((n) => n.nodeType === 3 ? n.textContent.trim() : n.tagName !== 'svg');
  const range = document.createRange(); if (text) range.selectNodeContents(text);
  return {
    color: cs.color, background: cs.backgroundColor,
    border: [cs.borderTopWidth, cs.borderTopStyle, cs.borderTopColor].join(' '), radius: cs.borderTopLeftRadius,
    fontSize: cs.fontSize, fontWeight: cs.fontWeight, padding: [cs.paddingBlockStart, cs.paddingInlineStart].join(' '),
    gap: cs.columnGap, icon: icon ? icon.getBoundingClientRect().width : null,
    iconFirst: !!icon && !!text && icon.getBoundingClientRect().right > range.getBoundingClientRect().right,
  }; }"""

#: ``<button class="btn btn-secondary btn-icon">`` שנוסף לשורת הקטגוריות ומוסר מיד: מה שהערכה נותנת ל**כפתור** עם
#: אותן שלוש מחלקות, באותה שורה של "לוחות פתקים".
PROBE_BUTTON_JS = f"""() => {{ const look = {LOOK_FN};
  const probe = document.createElement('button'); probe.type = 'button'; probe.className = 'btn btn-secondary btn-icon';
  probe.textContent = 'x'; document.querySelector('.categories-section').appendChild(probe);
  const value = look(probe); probe.remove(); return value; }}"""

#: ערכות מיובאות לדוגמה — המשתנים שהמפרסר מייצר, על ``:root``, כמו ב-``tests/test_edit_page_frame_browser.py``.
LIGHT_IMPORTED = (
    "--bg-primary:#f5efe6;--bg-secondary:#efe6d8;--bg-tertiary:#e8dcc8;--text-primary:#3b2f2a;"
    "--text-secondary:#6b5a50;--primary:#8a5a44;--glass:rgba(0,0,0,.04);--glass-border:rgba(0,0,0,.12)"
)
DARK_IMPORTED = (
    "--bg-primary:#1e1e1e;--bg-secondary:#252526;--bg-tertiary:#2d2d30;--text-primary:#d4d4d4;"
    "--text-secondary:#a0a0a0;--primary:#569cd6;--glass:rgba(255,255,255,.04);--glass-border:rgba(255,255,255,.12)"
)

SET_THEME_JS = """([theme, variables]) => { const root = document.documentElement;
  root.setAttribute('data-theme', theme);
  if (theme === 'custom') root.setAttribute('data-theme-type', 'custom'); else root.removeAttribute('data-theme-type');
  root.style.cssText = variables || ''; }"""

#: ``dark-mode.css`` מגדיר ``transition`` על הצבעים בערכות הכהות, ומדידה מיד אחרי החלפת ערכה תופסת גוון באמצע המעבר.
NO_TRANSITIONS = "*, *::before, *::after { transition: none !important; }"


def _themes() -> list[tuple[str, str, str | None]]:
    """``(שם, data-theme, משתנים)``: הערכות המובנות מ-``ALLOWED_UI_THEMES`` — בלי ``custom``, שהצבעים שלו תלויים
    במשתמש — ושתי ערכות מיובאות, בהירה וכהה."""
    from webapp.app import ALLOWED_UI_THEMES

    builtin = [(theme, theme, None) for theme in sorted(ALLOWED_UI_THEMES - {"custom"})]
    return builtin + [("imported-light", "custom", LIGHT_IMPORTED), ("imported-dark", "custom", DARK_IMPORTED)]


def test_the_extract_button_takes_the_look_of_the_note_boards_button_in_every_theme(
        admin_live_server, chromium_executable, wired_mongo, extract_env):
    """הכפתור נושא את המחלקות של "לוחות פתקים" (``btn btn-secondary btn-icon``), ולכן נראה כמוהו בכל ערכה: אותו גודל
    טקסט, ריפוד, פינות, רקע וצבעים, ואייקון באותו גודל לפני הטקסט. עד היום ``.docs-extract-btn`` הקטין אותו.

    **שני הבדלים שאינם מהמחלקות, אלא מסוג האלמנט** — "לוחות פתקים" הוא ``<a>``, והכפתור הוא ``<button>``: בניגודיות
    גבוהה ``high-contrast.css`` נותן לכל ``button`` גבול של 2px, ובערכה מיובאת ``dark-mode.css`` צובע כל ``a`` ב-
    ``--primary``. בשני המקרים הכפתור נמדד מול כפתור בדיקה עם אותן מחלקות באותה שורה — מה שהערכה נותנת לכפתור.
    """
    search = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, search) as page:
        search_docs(page, "מראה")
        wait_rendered(page)
        page.add_style_tag(content=NO_TRANSITIONS)
        looks = {}
        for name, theme, variables in _themes():
            page.evaluate(SET_THEME_JS, [theme, variables])
            looks[name] = (page.evaluate(f"(sel) => ({LOOK_FN})(document.querySelector(sel))", "[data-docs-extract]"),
                           page.evaluate(f"(sel) => ({LOOK_FN})(document.querySelector(sel))", BOARDS_BUTTON),
                           page.evaluate(PROBE_BUTTON_JS))

    for name, (button, boards, probe) in looks.items():
        assert button["icon"] == boards["icon"] and button["iconFirst"] and boards["iconFirst"], (name, button, boards)
        by_element = {"border"} if name == "high-contrast" else {"color"} if name.startswith("imported") else set()
        for key in ("color", "background", "border", "radius", "fontSize", "fontWeight", "padding", "gap"):
            expected = probe if key in by_element else boards
            assert button[key] == expected[key], (name, key, button[key], expected[key])
        for key in by_element:
            assert boards[key] != probe[key], (name, key, "ההבדל שהטסט מסביר כבר לא קיים — לעדכן את ה-docstring")


#: הנצנוץ: מה שמצויר מעל הכפתור (``::after``), והאנימציה שלו.
INVITE_JS = """() => { const b = document.querySelector('[data-docs-extract]');
  const a = document.getAnimations()
    .find((x) => x.effect && x.effect.target === b && x.effect.pseudoElement === '::after');
  const cs = getComputedStyle(b, '::after');
  return { content: cs.content, image: cs.backgroundImage,
           name: a ? a.animationName : null, state: a ? a.playState : null }; }"""

#: ``background-position`` של הנצנוץ ברגע ``t`` של הסבב: האנימציה נעצרת שם, נמדדת, וממשיכה.
INVITE_AT_JS = """(t) => { const b = document.querySelector('[data-docs-extract]');
  const a = document.getAnimations()
    .find((x) => x.effect && x.effect.target === b && x.effect.pseudoElement === '::after');
  a.pause(); a.currentTime = t;
  const position = getComputedStyle(b, '::after').backgroundPosition; a.play(); return position; }"""


def test_the_shimmer_runs_left_to_right_in_the_theme_colour_and_stops_while_extracting(
        admin_live_server, chromium_executable, wired_mongo, extract_env):
    """במצב רגיל פס של אור עובר על הכפתור בלולאה, משמאל לימין, כמו ב-``command-button`` של finesse. ב-
    ``background-position`` באחוזים, תמונה רחבה מהקופסה זזה ימינה כשהאחוז יורד — ולכן האחוז יורד לאורך הסבב.
    הצבע נגזר מ-``--primary`` של הערכה: שינוי שלו לבד משנה את הפס. בזמן חילוץ אין נצנוץ, ואחרי כשל שאולי יעבור הוא
    חוזר.
    """
    search, extract = DocsApi((200, ok_response())), DocsApi(None)
    with extract_page(admin_live_server, chromium_executable, search, extract) as page:
        search_docs(page, "נצנוץ")
        wait_rendered(page)
        idle = page.evaluate(INVITE_JS)
        positions = [float(page.evaluate(INVITE_AT_JS, t).split("%")[0]) for t in (0, 700, 1400, 2100)]
        page.evaluate(SET_THEME_JS, ["custom", LIGHT_IMPORTED])
        light = page.evaluate(INVITE_JS)["image"]
        page.evaluate(SET_THEME_JS, ["custom", LIGHT_IMPORTED.replace("--primary:#8a5a44", "--primary:#2f6f3e")])
        other_primary = page.evaluate(INVITE_JS)["image"]
        page.evaluate(SET_THEME_JS, ["dark", None])
        page.click('[data-docs-extract]')
        running = page.evaluate(INVITE_JS)
        extract.release(*RETRYABLE_FAILURE)
        back_js = f"() => {{ const s = ({INVITE_JS})(); return s.state === 'running' ? {{ok: true, ...s}} : s; }}"
        back = poll(page, back_js, "הנצנוץ חזר")

    assert (idle["name"], idle["state"]) == ("docsExtractInvite", "running"), idle
    assert positions == sorted(positions, reverse=True) and len(set(positions)) == 4, positions
    assert light != other_primary, (light, other_primary)
    assert (running["content"], running["name"]) == ("none", None), running
    assert back["name"] == "docsExtractInvite", back


#: עוצר את הנצנוץ בחלק ``fraction`` של הסבב (מהמשך שלו בדפדפן, ולא ממספר שמוקלד כאן), ומשאיר אותו עצור.
FREEZE_INVITE_JS = """(fraction) => { const b = document.querySelector('[data-docs-extract]');
  const a = document.getAnimations()
    .find((x) => x.effect && x.effect.target === b && x.effect.pseudoElement === '::after');
  a.pause(); a.currentTime = a.effect.getComputedTiming().duration * fraction; }"""

#: רגעים בסבב של ``command-button`` (גרדיאנט ברוחב 250%, ``background-position`` מ-130% ל-‎-130%), כחלק מהסבב.
#: נמדדו בצילומים כל 40ms בכרומיום 158, 29.11.2026: הפס הראשון נראה ב-16%–46% של הסבב, השני ב-80%–99%, וביניהם
#: ולפניהם אין פס.
INVITE_QUIET = (0.05, 0.64)
INVITE_PASSES = (0.30, 0.90)


def test_the_shimmer_keeps_the_rhythm_of_the_original_two_passes_each_cycle(
        admin_live_server, chromium_executable, wired_mongo, extract_env):
    """הקצב של הנצנוץ הוא הקצב של ``command-button``: בכל סבב עובר פס מלא, ואחריו נכנס פס שני — כי הרקע חוזר על
    עצמו — שנקטע כשהסבב מתחיל מחדש. הקצב הוא המסר: נצנוצים תכופים אומרים שהתשובה תגיע מהר. עד 29.11.2026 היה כאן
    ``background-repeat: no-repeat``, שסילק את הפס השני ואיתו חצי מהנצנוצים, והנצנוץ נראה איטי.

    הכפתור מצולם כשהנצנוץ עצור: ברגעים השקטים הצילום זהה, ובאמצע כל אחד משני המעברים הוא שונה מהם.
    """
    search = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, search) as page:
        search_docs(page, "קצב")
        wait_rendered(page)
        page.add_style_tag(content=NO_TRANSITIONS)
        page.evaluate(SET_THEME_JS, ["dark", None])
        page.mouse.move(0, 0)
        frames = {}
        for fraction in INVITE_QUIET + INVITE_PASSES:
            page.evaluate(FREEZE_INVITE_JS, fraction)
            frames[fraction] = page.locator('[data-docs-extract]').screenshot()

    quiet = [frames[f] for f in INVITE_QUIET]
    assert quiet[0] == quiet[1], "ברגעים השקטים הכפתור אמור להיראות אותו דבר"
    for fraction in INVITE_PASSES:
        assert frames[fraction] != quiet[0], f"אין פס ב-{fraction:.0%} של הסבב"


#: התנועה של הכפתור עצמו (בלי ``transition`` של CSS ובלי הנצנוץ): שינוי הרוחב, הקפיצה, ו"מחלץ" — האם הוא כבר זז.
MOTION_JS = """() => { const b = document.querySelector('[data-docs-extract]');
  const own = document.getAnimations().filter((a) => a.effect && a.effect.target === b && !a.effect.pseudoElement
                                                && !(a instanceof CSSTransition));
  const frames = (a) => a.effect.getKeyframes();
  const size = own.find((a) => frames(a).some((k) => 'minWidth' in k || 'width' in k));
  const press = own.find((a) => frames(a).some((k) => 'transform' in k));
  const label = b.querySelector('.agent-thinking-label');
  return {
    running: b.classList.contains('is-running'), thinking: b.classList.contains('is-thinking'),
    size: size ? { prop: 'minWidth' in frames(size)[0] ? 'minWidth' : 'width',
                   frames: frames(size).map((k) => parseFloat(k.minWidth || k.width)),
                   duration: size.effect.getTiming().duration } : null,
    press: press ? { frames: frames(press).map((k) => k.transform),
                     duration: press.effect.getTiming().duration } : null,
    labelMoves: !!label && getComputedStyle(label).animationName !== 'none',
    width: b.offsetWidth, minWidth: getComputedStyle(b).minWidth, style: b.getAttribute('style'),
    thinkingAt: window.__thinkingAt === undefined ? null : window.__thinkingAt,
    sizeDoneAt: window.__sizeDoneAt === undefined ? null : window.__sizeDoneAt,
  }; }"""

#: רושם את הרגע (בשעון של האנימציות) שבו ``is-thinking`` נוסף לכפתור.
WATCH_THINKING_JS = """() => { const b = document.querySelector('[data-docs-extract]'); window.__thinkingAt = null;
  new MutationObserver(() => { if (window.__thinkingAt === null && b.classList.contains('is-thinking'))
    window.__thinkingAt = document.timeline.currentTime; }).observe(b, { attributes: true }); }"""

#: רושם את הרגע שבו אנימציית הרוחב שרצה עכשיו על הכפתור נגמרה. ``startTime`` עוד ``null`` מיד אחרי הלחיצה (האנימציה
#: ממתינה לפריים הראשון), ולכן נמדד הסיום עצמו.
WATCH_SIZE_JS = """() => { const b = document.querySelector('[data-docs-extract]'); window.__sizeDoneAt = null;
  const size = document.getAnimations().find((a) => a.effect && a.effect.target === b && !a.effect.pseudoElement
    && a.effect.getKeyframes().some((k) => 'minWidth' in k || 'width' in k));
  if (size) size.finished.then(() => { window.__sizeDoneAt = document.timeline.currentTime; }, () => {}); }"""

QUIET_JS = f"() => {{ const s = ({MOTION_JS})(); return !s.size && !s.press ? {{ok: true, ...s}} : s; }}"


def test_a_click_shrinks_the_button_to_the_running_label_and_the_thinking_starts_after_it(
        admin_live_server, chromium_executable, wired_mongo, extract_env):
    """בלחיצה הכפתור מתכווץ לרוחב של "מחלץ" (``morph-popover``) וקופץ (``command-button``), ו"מחלץ" מתחיל לזוז רק
    כשהכיווץ נגמר. אחרי כשל שאולי יעבור הכפתור מתרחב בחזרה לרוחב שהיה לו, ושום סגנון לא נשאר עליו.

    התזמונים נקראים מ-``AnimUtils.MOTION`` ולא מוקלדים כאן. הכיווץ מונפש ב-``min-width`` וההרחבה ב-``width``
    (``animateSize`` ב-``utils/animations.js``).
    """
    search, extract = DocsApi((200, ok_response())), DocsApi(None)
    with extract_page(admin_live_server, chromium_executable, search, extract) as page:
        search_docs(page, "תנועה")
        wait_rendered(page)
        motion = page.evaluate("() => window.AnimUtils.MOTION")
        before = page.evaluate(MOTION_JS)
        page.evaluate(WATCH_THINKING_JS)
        page.click('[data-docs-extract]')
        clicked = page.evaluate(MOTION_JS)
        page.evaluate(WATCH_SIZE_JS)
        thinking = poll(page, f"() => {{ const s = ({MOTION_JS})(); return s.thinking ? {{ok: true, ...s}} : s; }}",
                        "\"מחלץ\" התחיל לזוז")
        extract.release(*RETRYABLE_FAILURE)
        poll(page, f"() => {{ const s = ({MOTION_JS})(); return !s.running ? {{ok: true}} : s; }}", "החילוץ נגמר")
        growing = page.evaluate(MOTION_JS)
        done = poll(page, QUIET_JS, "התנועה נגמרה")

    assert not before["running"] and before["size"] is None and before["press"] is None, before
    assert clicked["running"] and not clicked["thinking"] and not clicked["labelMoves"], clicked
    size, press = clicked["size"], clicked["press"]
    assert size["prop"] == "minWidth" and size["duration"] == motion["extractMorph"]["duration"], size
    assert abs(size["frames"][0] - before["width"]) < 1 and size["frames"][1] < size["frames"][0] - 40, (size, before)
    assert press["duration"] == motion["extractPress"]["duration"], press
    assert f"scale({motion['extractPress']['scale']})" in press["frames"], press
    assert thinking["labelMoves"], thinking
    assert thinking["sizeDoneAt"] is not None and thinking["thinkingAt"] >= thinking["sizeDoneAt"], thinking
    assert growing["size"]["prop"] == "width" and not growing["thinking"], growing
    assert abs(done["width"] - before["width"]) < 1 and done["minWidth"] == "auto" and done["style"] is None, done


def test_an_extract_that_ends_during_the_press_grows_back_to_the_real_width(
        admin_live_server, chromium_executable, wired_mongo, extract_env):
    """חילוץ שנגמר בזמן הקפיצה — למשל כשל מהיר. ``animateWidth`` מודד ב-``getBoundingClientRect``, שכולל את ה-``scale``
    של הקפיצה, ולכן הקפיצה מבוטלת לפני ההרחבה. בלי הביטול, ההרחבה הייתה מכוונת לרוחב מוגדל, וקופצת בסוף לרוחב האמיתי.
    """
    body = {"ok": False, "error": "extract_failed", "retry": True}
    search, extract = DocsApi((200, ok_response())), DocsApi(None)
    with extract_page(admin_live_server, chromium_executable, search, extract) as page:
        search_docs(page, "מהיר")
        wait_rendered(page)
        before = page.evaluate(MOTION_JS)
        page.click('[data-docs-extract]')
        # הכפתור כבר התכווץ, והקפיצה עוד מחזיקה אותו מוגדל: בלי הכיווץ אין ממה להתרחב, ובלי הקפיצה אין מה לבטל.
        shrunk = f"""() => {{ const s = ({MOTION_JS})();
          return s.press && s.width < {before['width']} - 40 ? {{ok: true}} : s; }}"""
        poll(page, shrunk, "הכפתור התכווץ והקפיצה עוד רצה")
        extract.release(502, body)
        growing = poll(page, f"() => {{ const s = ({MOTION_JS})(); return !s.running ? {{ok: true, ...s}} : s; }}",
                       "החילוץ נגמר")
        done = poll(page, QUIET_JS, "התנועה נגמרה")

    assert growing["press"] is None, growing
    assert growing["size"]["prop"] == "width", growing
    assert abs(growing["size"]["frames"][-1] - before["width"]) < 1, (growing["size"], before["width"])
    assert abs(done["width"] - before["width"]) < 1, (done, before)


#: אנימציות של ``Element.animate`` על הכפתור ועל התוכן שלו — בלי ``transition`` ובלי ``animation`` של CSS.
SCRIPTED_JS = """() => { const b = document.querySelector('[data-docs-extract]');
  return document.getAnimations().filter((a) => a.effect && a.effect.target
    && (a.effect.target === b || b.contains(a.effect.target))
    && !(a instanceof CSSTransition) && !(a instanceof CSSAnimation)).length; }"""


def test_reduced_motion_gets_the_same_states_without_shimmer_shrink_press_or_thinking_motion(
        admin_live_server, chromium_executable, wired_mongo, extract_env):
    """מי שביקש פחות תנועה מקבל את אותם מצבים — "מחלץ", הכפתור המושבת, והחזרה אחרי כשל שאולי יעבור — בלי נצנוץ, בלי
    כיווץ, בלי קפיצה, ובלי השימר והנקודות של "מחלץ". ``is-thinking`` נוסף מיד, כי אין כיווץ לחכות לו."""
    search, extract = DocsApi((200, ok_response())), DocsApi(None)
    with extract_page(admin_live_server, chromium_executable, search, extract) as page:
        page.emulate_media(reduced_motion="reduce")
        search_docs(page, "פחות תנועה")
        wait_rendered(page)
        idle = page.evaluate(INVITE_JS)
        page.click('[data-docs-extract]')
        clicked = page.evaluate(MOTION_JS)
        scripted = page.evaluate(SCRIPTED_JS)
        extract.release(*RETRYABLE_FAILURE)
        poll(page, f"() => {{ const s = ({MOTION_JS})(); return !s.running ? {{ok: true}} : s; }}", "החילוץ נגמר")
        after = page.evaluate(INVITE_JS)
        scripted_after = page.evaluate(SCRIPTED_JS)

    assert (idle["content"], idle["name"]) == ("none", None), idle
    assert clicked["running"] and clicked["thinking"] and not clicked["labelMoves"], clicked
    assert clicked["size"] is None and clicked["press"] is None and scripted == 0, (clicked, scripted)
    assert (after["content"], after["name"], scripted_after) == ("none", None, 0), (after, scripted_after)


def test_on_a_narrow_phone_the_button_stays_on_one_line(admin_live_server, chromium_executable, wired_mongo,
                                                        extract_env):
    """"בקשו מהסוכן לחלץ" ארוך בהרבה מ"חלץ". בטלפון צר הכפתור נשאר בשורה אחת, בגובה של "לוחות פתקים", ובלי גלילה לרוחב.
    ``white-space: nowrap`` של ``.btn`` (``base.html``) הוא שמחזיק את השורה."""
    search = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, search, viewport={"width": 320, "height": 700}) as page:
        search_docs(page, "טלפון")
        wait_rendered(page)
        # באותו גופן: "לוחות פתקים" הוא קישור, ויורש את Heebo; זה ``<button>``, שלא יורש גופן ומוצג ב-Arial, והשורה שלו נמוכה יותר.
        state = page.evaluate("""(boards) => { const b = document.querySelector('[data-docs-extract]');
          document.querySelector(boards).style.fontFamily = getComputedStyle(b).fontFamily;
          const text = b.querySelector('span'); const r = b.getBoundingClientRect();
          return { lines: text.getClientRects().length, height: r.height, left: r.left, right: r.right,
                   boards: document.querySelector(boards).getBoundingClientRect().height,
                   overflow: b.scrollWidth > b.clientWidth,
                   pageScroll: document.documentElement.scrollWidth > window.innerWidth }; }""", BOARDS_BUTTON)

    assert state["lines"] == 1 and not state["overflow"], state
    assert abs(state["height"] - state["boards"]) < 0.5, state
    assert state["left"] >= 0 and state["right"] <= 320 and not state["pageScroll"], state


# ---------------------------------------------------------------------------
# מה קורה לכפתור כשהחילוץ נגמר
# ---------------------------------------------------------------------------

#: רושם, ברגע שהכפתור יוצא מהעמוד, את האנימציות שרצות על השורה שלו. הקיפול נוצר באותה פעולה שמוציאה את הכפתור
#: (``animateHeight`` מריץ את ההוצאה בתוכה), ולכן הוא כבר קיים כשה-``MutationObserver`` רץ.
WATCH_LEAVE_JS = """() => { const button = document.querySelector('[data-docs-extract]');
  const row = button.parentElement; window.__left = null;
  new MutationObserver(() => { if (window.__left === null && !button.isConnected) window.__left = {
      folds: row.getAnimations().map((a) => ({ frames: a.effect.getKeyframes().map((k) => k.minHeight || null),
                                               duration: a.effect.getTiming().duration })) }; })
    .observe(row, { childList: true }); }"""

#: אחרי שהחילוץ נגמר: האם הכפתור בעמוד ובאיזה מצב, האם התשובה מוצגת ומקבלת את הפוקוס, והשורה של הכפתור.
AFTER_JS = """() => { const bar = document.querySelector('[data-testid="docs-extract"]');
  const button = bar && bar.querySelector('[data-docs-extract]');
  const box = bar && bar.querySelector('[data-docs-extract-result]');
  const row = bar && bar.firstElementChild;
  return { bar: !!bar, button: !!button, running: !!button && button.classList.contains('is-running'),
           disabled: !!button && button.getAttribute('aria-disabled') === 'true',
           label: button ? button.textContent.trim() : null,
           focusOnButton: !!button && document.activeElement === button,
           focusOnAnswer: !!box && document.activeElement === box, answerShown: !!box && !box.hidden,
           rowHeight: row ? row.getBoundingClientRect().height : null,
           rowStyle: row ? row.getAttribute('style') : null,
           rowAnimations: row ? row.getAnimations().length : null, left: window.__left || null }; }"""


def after_until(field: str, value: bool, waiting: str) -> str:
    """ביטוי ל-``poll``: המצב של ``AFTER_JS`` כשהשדה ``field`` שווה ל-``value``."""
    expected = "true" if value else "false"
    return f"() => {{ const s = ({AFTER_JS})(); return s.{field} === {expected} ? {{ok: true, ...s}} : s; }}"


@pytest.mark.parametrize("motion", ["full", "reduced"])
def test_after_an_answer_the_button_leaves_its_row_folds_and_the_focus_moves_to_the_answer(
        admin_live_server, chromium_executable, wired_mongo, extract_env, motion):
    """אחרי "נמצא" הכפתור יורד: הנצנוץ שלו מזמין ללחוץ, ולחיצה כאן רק הייתה מריצה שוב את אותו חילוץ. השורה שלו
    מתקפלת בקפיץ (``MOTION.extractCollapse``, התנועה של ``sidebar-collapse``) כך שהתשובה עולה למקומו, ובפחות תנועה היא
    נעלמת בלי אנימציה. מי שהפעיל את הכפתור מהמקלדת לא נשאר עם פוקוס על כפתור שכבר לא בעמוד: הפוקוס עובר לתשובה."""
    search, extract = DocsApi((200, ok_response())), DocsApi(None)
    with extract_page(admin_live_server, chromium_executable, search, extract) as page:
        if motion == "reduced":
            page.emulate_media(reduced_motion="reduce")
        search_docs(page, "תשובה")
        wait_rendered(page)
        collapse = page.evaluate("() => window.AnimUtils.MOTION.extractCollapse")
        page.evaluate(WATCH_LEAVE_JS)
        page.focus('[data-docs-extract]')
        page.keyboard.press("Enter")
        poll(page, until(EXTRACT_STATE_JS, "running", "not running yet"), "החילוץ רץ")
        extract.release(200, FOUND)
        left = poll(page, after_until("button", False, "הכפתור עוד בעמוד"), "הכפתור ירד")
        folded = f"() => {{ const s = ({AFTER_JS})(); return s.rowAnimations === 0 ? {{ok: true, ...s}} : s; }}"
        done = poll(page, folded, "הקיפול נגמר")

    assert left["answerShown"] and left["focusOnAnswer"], left
    folds = left["left"]["folds"]
    if motion == "full":
        assert len(folds) == 1 and folds[0]["duration"] == collapse["duration"], folds
        assert folds[0]["frames"][0] != "0px" and folds[0]["frames"][-1] == "0px", folds
    else:
        assert folds == [], folds
    assert done["rowHeight"] == 0 and done["rowStyle"] is None and done["focusOnAnswer"], done


#: איך עונה ה-``extract`` בטסט הבא: JSON כמו של השרת (עם ``retry`` כמו שהוא נותן אותו), HTML של פרוקסי, או ניתוק.
FAILURES = [
    pytest.param(("json", 429, {"ok": False, "error": "extract_quota", "retry": True}), True, id="quota"),
    pytest.param(("json", 503, {"ok": False, "error": "extract_misconfigured", "retry": False}), False,
                 id="misconfigured"),
    pytest.param(("json", 409, {"ok": False, "error": "sections_gone", "retry": False}), False, id="sections-gone"),
    pytest.param(("html", 502, "<html><body>Bad Gateway</body></html>"), True, id="not-json"),
    pytest.param(("abort", None, None), True, id="network"),
]


@pytest.mark.parametrize("answer,stays", FAILURES)
def test_after_a_failure_the_button_stays_only_when_trying_again_can_help(
        admin_live_server, chromium_executable, wired_mongo, extract_env, answer, stays):
    """כשל שאולי יעבור — מגבלת קצב, תשובה שאינה JSON מפרוקסי, ניתוק רשת — משאיר את הכפתור: הוא חוזר למצבו, והנצנוץ
    איתו, כהזמנה לנסות שוב. כשל שניסיון חוזר ייכשל בו שוב באותו אופן (``retry: false`` מהשרת) מוריד אותו. בשני המקרים
    ההודעה שמסבירה מה קרה מוצגת.

    הכפתור מופעל מהמקלדת, והפוקוס לא נופל לראש העמוד: כשהכפתור נשאר הוא עדיין עליו — בזמן ריצה הכפתור ``aria-disabled``
    ולא ``disabled``, שהיה מעביר את הפוקוס ל-``body`` כבר בלחיצה — וכשהכפתור יורד, הפוקוס עובר להודעה."""
    kind, status, body = answer

    def handle(route):
        if kind == "abort":
            route.abort()
        elif kind == "html":
            route.fulfill(status=status, content_type="text/html", body=body)
        else:
            route.fulfill(status=status, content_type="application/json", body=json.dumps(body))

    search = DocsApi((200, ok_response()))
    with files_page(admin_live_server, chromium_executable, search) as page:
        page.route(re.compile(r".*/api/search/docs/extract$"), handle)
        search_docs(page, "כשל")
        wait_rendered(page)
        page.focus('[data-docs-extract]')
        page.keyboard.press("Enter")
        problem = poll(page, until(EXTRACT_STATE_JS, "problem", "no answer yet"), "הודעת כשל")
        settled = poll(page, after_until("running", False, "עוד רץ"), "החילוץ נגמר")
        invite = page.evaluate(INVITE_JS) if settled["button"] else None

    assert problem["problem"], problem
    assert settled["button"] is stays, settled
    if stays:
        assert (settled["disabled"], settled["label"]) == (False, EXTRACT_LABEL), settled
        assert invite["name"] == "docsExtractInvite", invite
        assert settled["focusOnButton"], settled
    else:
        assert settled["focusOnAnswer"], settled


def test_a_new_search_after_an_answer_brings_the_button_back(
        admin_live_server, chromium_executable, wired_mongo, extract_env):
    """הכפתור שירד אחרי תשובה חוזר עם החיפוש הבא, בתנאים הרגילים — יש תוצאות וההגדרות של החילוץ קיימות — והתשובה
    הקודמת לא נשארת."""
    search, extract = DocsApi((200, ok_response()), (200, ok_response())), DocsApi((200, FOUND))
    with extract_page(admin_live_server, chromium_executable, search, extract) as page:
        search_docs(page, "ראשון")
        wait_rendered(page)
        page.click('[data-docs-extract]')
        poll(page, after_until("button", False, "הכפתור עוד בעמוד"), "הכפתור ירד")
        page.fill("#globalSearchInput", "שני")
        page.press("#globalSearchInput", "Enter")
        back = poll(page, after_until("button", True, "אין כפתור"), "הכפתור חזר")
        state = page.evaluate(EXTRACT_STATE_JS)
        invite = page.evaluate(INVITE_JS)

    assert [r["query"] for r in search.requests] == ["ראשון", "שני"]
    assert (back["label"], back["disabled"], back["answerShown"]) == (EXTRACT_LABEL, False, False), back
    assert not state["found"] and invite["name"] == "docsExtractInvite", (state, invite)


def test_a_late_answer_of_an_old_search_leaves_the_button_of_the_new_search_alone(
        admin_live_server, chromium_executable, wired_mongo, extract_env):
    """החילוץ של החיפוש הקודם נתקע, ובינתיים החיפוש החדש כבר הציג כפתור משלו. כשהתשובה הישנה — "נמצא" — מגיעה, היא לא
    מורידה את הכפתור החדש ולא מוצגת: היא שייכת לכפתור שכבר לא בעמוד."""
    search, extract = DocsApi((200, ok_response()), (200, ok_response())), DocsApi(None)
    with extract_page(admin_live_server, chromium_executable, search, extract) as page:
        search_docs(page, "ישן")
        wait_rendered(page)
        page.click('[data-docs-extract]')
        poll(page, until(EXTRACT_STATE_JS, "running", "not running yet"), "החילוץ רץ")
        page.fill("#globalSearchInput", "חדש")
        page.press("#globalSearchInput", "Enter")
        poll(page, f"() => {{ const s = ({AFTER_JS})(); return s.button && !s.running ? {{ok: true}} : s; }}",
             "הכפתור של החיפוש החדש")
        with page.expect_event("requestfinished", lambda request: request.url.endswith("/api/search/docs/extract")):
            extract.release(200, FOUND)
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            state = page.evaluate(AFTER_JS)
            shown = page.evaluate(EXTRACT_STATE_JS)
            assert state["button"] and not state["running"] and not shown["found"], (state, shown)
            time.sleep(0.1)

    assert (state["label"], state["disabled"]) == (EXTRACT_LABEL, False), state
