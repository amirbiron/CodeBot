"""אחרי "תוכן" שלא מצא — ההצעה לחפש כל מילה בנפרד, ב-``global_search.js`` האמיתי בכרומיום.

השרת אומר מתי להציע (``words_search_suggested`` בתשובה של ``/api/search/global``); הדפדפן מציג שורה וכפתור,
והכפתור מריץ את אותה שאילתה כ"טקסט", מהעמוד הראשון. התשובות של ה-API מדומות, והעמוד הוא שלד עם הפקדים
ש-``global_search.js`` קורא. בלי ההצעה (הקוד שלפני דצמבר 2026) אין כפתור, והבדיקה הראשונה נכשלת.

מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``).
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

STATIC_DIR = Path(__file__).resolve().parent.parent / "webapp" / "static"
ORIGIN = "http://127.0.0.1:9"

PAGE = (
    '<!doctype html><html dir="rtl" lang="he"><head><meta charset="utf-8">'
    '<script src="/static/js/utils/file-name.js"></script>'
    '<script src="/static/js/utils/size-format.js"></script></head><body>'
    '<input id="globalSearchInput" value="user get"><button id="searchBtn">חפש</button>'
    '<select id="searchType"><option value="content" selected>תוכן</option><option value="text">טקסט</option></select>'
    '<div id="searchSuggestions" hidden></div>'
    '<div id="searchResultsContainer" style="display:none"><div id="searchInfo"></div>'
    '<div id="searchResults"></div><div id="searchPagination"></div></div>'
    '<script src="/static/js/global_search.js" defer></script>'
    "</body></html>"
)

EMPTY = {"success": True, "query": "user get", "total_results": 0, "page": 1, "per_page": 10, "results": []}
FOUND = {"success": True, "query": "user get", "total_results": 1, "page": 1, "per_page": 10, "results": [
    {"file_id": "f1", "file_name": "a.py", "language": "python",
     "excerpt": {"kind": "code", "text": "user = get()", "mark": {"mode": "words", "terms": ["user", "get"]}},
     "score": 2.0, "size": 12, "updated_at": "2026-12-18T10:00:00+00:00"},
]}


@contextlib.contextmanager
def _page(executable, answers, html=PAGE):
    """העמוד, הקבצים הסטטיים מהדיסק, ו-``answers`` — תשובה לכל בקשת חיפוש, לפי הסדר (האחרונה חוזרת על עצמה).
    ``sent`` — מה שנשלח."""
    sent: list[dict] = []
    errors: list[str] = []
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=executable) if executable else pw.chromium.launch()
        except Exception as exc:  # noqa: BLE001 — כל כשל השקה פירושו אין דפדפן
            pytest.skip(f"אין Chromium זמין: {exc}")
        try:
            page = browser.new_page(locale="he-IL")
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("dialog", lambda dialog: (errors.append(f"dialog: {dialog.message}"), dialog.dismiss()))

            def serve(route):
                path = urlsplit(route.request.url).path
                if path == "/search":
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
                elif path == "/api/search/global":
                    sent.append(json.loads(route.request.post_data or "{}"))
                    route.fulfill(status=200, content_type="application/json",
                                  body=json.dumps(answers[min(len(sent), len(answers)) - 1]))
                elif path.startswith("/static/"):
                    target = (STATIC_DIR / path[len("/static/"):]).resolve()
                    if target.is_file() and STATIC_DIR.resolve() in target.parents:
                        kind = "application/javascript" if target.suffix == ".js" else "application/json"
                        route.fulfill(status=200, content_type=kind, body=target.read_text(encoding="utf-8"))
                    else:
                        route.fulfill(status=404, body="")
                else:
                    route.fulfill(status=404, body="")

            page.route("**/*", serve)
            page.goto(f"{ORIGIN}/search", wait_until="load")
            yield page, sent, errors
        finally:
            browser.close()


def test_the_offer_runs_the_same_query_as_a_words_search(chromium_executable):
    answers = [dict(EMPTY, words_search_suggested=True), FOUND]
    with _page(chromium_executable, answers) as (page, sent, errors):
        page.evaluate("() => window.performGlobalSearch()")
        button = page.locator("#searchResults button")
        button.wait_for(state="visible")
        assert button.inner_text() == "חפש כל מילה בנפרד"
        assert "המחרוזת המדויקת לא נמצאה" in page.inner_text("#searchResults")

        button.click()
        page.locator(".search-result-card").first.wait_for(state="attached")

        assert [(b["query"], b["search_type"], b["page"]) for b in sent] == [
            ("user get", "content", 1), ("user get", "text", 1)], sent
        assert page.evaluate("() => document.getElementById('searchType').value") == "text"
        assert not errors, errors


def test_no_offer_when_the_server_does_not_suggest_it(chromium_executable):
    with _page(chromium_executable, [dict(EMPTY, words_search_suggested=False)]) as (page, sent, errors):
        page.evaluate("() => window.performGlobalSearch()")
        page.locator("#searchResults p").first.wait_for(state="attached")
        assert page.locator("#searchResults button").count() == 0
        assert page.inner_text("#searchResults") == "לא נמצאו תוצאות"
        assert not errors, errors


#: אותו עמוד, עם שפה שנבחרה בסינון — ``getSelectedLanguages`` קורא את ``#filterLanguages``.
FILTERED_PAGE = PAGE.replace(
    '<div id="searchSuggestions" hidden></div>',
    '<select id="filterLanguages" multiple><option value="python" selected>python</option></select>'
    '<div id="searchSuggestions" hidden></div>',
)

OFFER = dict(EMPTY, words_search_suggested=True)


def _show_offer(page):
    page.evaluate("() => window.performGlobalSearch()")
    page.locator("#searchResults button").wait_for(state="visible")


def test_editing_the_query_takes_the_offer_away(chromium_executable):
    """ההצעה מתארת את השאילתה שחיפשו. הקלדה בשדה מורידה אותה, לפני שאפשר ללחוץ עליה."""
    with _page(chromium_executable, [OFFER]) as (page, sent, errors):
        _show_offer(page)
        page.type("#globalSearchInput", "x")
        assert page.locator("#searchResults button").count() == 0
        assert len(sent) == 1, sent
        assert not errors, errors


def test_a_query_changed_without_typing_is_not_searched_by_the_offer(chromium_executable):
    """שינוי של השדה בלי ``input`` (כמו כפתור הניקוי): הלחיצה לא שולחת חיפוש, וההצעה יורדת."""
    with _page(chromium_executable, [OFFER, FOUND]) as (page, sent, errors):
        _show_offer(page)
        page.evaluate("() => { document.getElementById('globalSearchInput').value = 'other words'; }")
        page.click("#searchResults button")
        page.wait_for_timeout(300)
        assert len(sent) == 1, sent
        assert page.locator("#searchResults button").count() == 0
        assert not errors, errors


def test_a_second_click_does_not_send_a_second_search(chromium_executable):
    """אחרי לחיצה הכפתור ננעל עד שהתשובה מחליפה את התוצאות."""
    with _page(chromium_executable, [OFFER, FOUND]) as (page, sent, errors):
        _show_offer(page)
        page.evaluate("() => { const b = document.querySelector('#searchResults button'); b.click(); b.click(); }")
        page.locator(".search-result-card").first.wait_for(state="attached")
        assert [b["search_type"] for b in sent] == ["content", "text"], sent
        assert not errors, errors


def test_with_a_language_filter_the_offer_says_so(chromium_executable):
    """עם סינון שפה, "לא נמצאה" נכון רק לשפות שנבחרו. החיפוש לפי מילים נשלח עם אותו סינון."""
    with _page(chromium_executable, [OFFER, FOUND], html=FILTERED_PAGE) as (page, sent, errors):
        _show_offer(page)
        assert "המחרוזת המדויקת לא נמצאה בשפות שנבחרו." in page.inner_text("#searchResults")
        page.click("#searchResults button")
        page.locator(".search-result-card").first.wait_for(state="attached")
        assert [b.get("filters") for b in sent] == [{"languages": ["python"]}] * 2, sent
        assert not errors, errors
