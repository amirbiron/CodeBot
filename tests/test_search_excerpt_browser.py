"""הכרטיסים של החיפוש הגלובלי עם הקטע החדש — בכרומיום אמיתי, בעמוד ``/files`` האמיתי, מול ה-API האמיתי.

**מה נבדק.** קובץ Markdown מקבל כרטיס מרונדר — גם אצל משתמש שאינו אדמין — וההתאמה מסומנת ונראית בתוך החלון המכווץ
(לפי המלבן שלה, גם כשהחלון נגלל אליה). מילה שנמצאה בכתובת של קישור מציגה את המקור, התאמה בתוך ``::: details`` סגור
פותחת אותו, אימוג'י לפני ההתאמה לא מזיז את הסימון, "טקסט" מסמן מילה שלמה בלבד, קישור לעוגן שמחוץ לקטע מוביל למסמך,
וקובץ קוד מקבל שורות שלמות עם ההתאמה מסומנת.

**מה מדומה.** רק המסד של המנוע (``search_engine.db``): המנוע קורא מ-``database.db`` של הבוט ולא מהמסד של הוובאפ
שהפיקסצ'ר ``wired_mongo`` מפנה. מכאן והלאה הכול אמיתי — ``api_search_global``, הקטע (``services/search_excerpt.py``),
התבנית, ה-CSS, ה-JS, הבאנדל וה-CSP של העמוד. בקשות לכל מארח אחר נקטעות.

מדולג כשאין Chromium, וגם כשאין מונגו אמיתי: ``/files`` מריץ צינורות ``aggregate`` שהדמה של המסד אינה מכירה.
"""

from __future__ import annotations

import contextlib
from datetime import datetime, timezone
from urllib.parse import urlsplit

import pytest
from bson import ObjectId

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import poll

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import Error as PlaywrightError  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

TABLET = {"width": 1280, "height": 800}

#: משתמש שאינו אדמין (``admin_live_server`` מגדיר ``ADMIN_USER_IDS=1``).
REGULAR_USER = 2

TABLE_ROWS = "\n".join(f"| שורה {i} | ערך {i} |" for i in range(200))

FILES = {
    "table.md": (f"# מדריך\n\nפתיחה.\n\n## טבלת `ערכים`\n\n::: note הערה\n| שם | ערך |\n|---|---|\n{TABLE_ROWS}\n"
                 ":::\n\nסוף.\n"),
    "link.md": "# קישורים\n\nקראו את [המדריך](https://example.com/zzqqurl/page) לפני שמתחילים.\n",
    "details.md": "# פרטים\n\n::: details לחצו לפתיחה\nהמילה החבויה נמצאת כאן.\n:::\n\nאחרי.\n",
    "emoji.md": "# חגיגה\n\n🎉🎉🎉 שלום עולם יפה, עם עוד מילים.\n",
    "words.md": "# מילים\n\nreport ראשון, port שני ו-port_number שלישי.\n",
    "anchor.md": "# עוגנים\n\nראו [את הסעיף האחר](#סעיף-רחוק) למטה.\n\n"
                 + "\n\n".join(f"פסקה {i} שממלאת את התקציב של הקטע, עם מספיק מילים כדי שתתפוס מקום." for i in range(60))
                 + "\n\n## סעיף רחוק\n\nכאן.\n",
    "far.py": "".join(f"filler_{i} = '{'x' * 60}'\n" for i in range(12)) + "def needle_func():\n    return 1\n",
    # ``\r`` בודד: הפרסור מסרב (``InconsistentLineEndings``), והקטע הוא מקור — שממולא מיד, בלי לחכות לרינדור. שורות
    # ארוכות, שנשברות בתצוגה לעשרות שורות, כדי שהקטע יהיה גבוה מהחלון המכווץ.
    "old_mac.md": "\r".join(f"שורה {i} " + ("zzsrcmark " if i == 6 else "") + "מילה ארוכה " * 150
                            for i in range(10)) + "\r",
    # אותו עוגן מפורש בשני קבצים — שני כרטיסים באותו עמוד.
    "anchor_a.md": "# א\n\n## יעד <a id=\"zzsame\"></a>\n\nטקסט עם zzanch ו-[קפיצה](#zzsame).\n",
    "anchor_b.md": "# ב\n\n## יעד <a id=\"zzsame\"></a>\n\nעוד טקסט עם zzanch ו-[קפיצה](#zzsame).\n",
    # קובץ ריק: "מטושטש" מוצא אותו לפי השם, ואין ממה לבנות קטע.
    "zzemptyname.md": "",
}


def _doc(name: str, oid: ObjectId) -> dict:
    now = datetime.now(timezone.utc)
    return {"_id": oid, "file_name": name, "code": FILES[name], "tags": [], "version": 1,
            "programming_language": "markdown" if name.endswith(".md") else "python",
            "created_at": now, "updated_at": now}


@pytest.fixture
def searchable(wired_mongo, monkeypatch):
    """הקבצים של המשתמש: במסד של המנוע (מדומה) ובמסד של הוובאפ (אמיתי, בשביל המזהה של הקישור ``/md/``)."""
    import search_engine as se
    import webapp.app as wa

    ids = {name: ObjectId() for name in FILES}
    database = wa.get_db()
    database.code_snippets.delete_many({})
    for user in (1, REGULAR_USER):
        for name in FILES:
            database.code_snippets.insert_one(dict(_doc(name, ObjectId()), user_id=user, is_active=True))

    class EngineDB:
        def get_user_files(self, user_id, limit=50, *, skip=0, projection=None, raise_on_error=False):
            return [] if skip else [_doc(n, ids[n]) for n in FILES]

        def get_latest_versions_by_names(self, user_id, names, projection=None):
            return {n: _doc(n, ids[n]) for n in names if n in FILES}

    monkeypatch.setattr(se, "db", EngineDB(), raising=False)
    monkeypatch.setattr(se.config, "SEARCH_MEMORY_INDEX_ENABLED", True, raising=False)
    monkeypatch.setattr(wa, "search_engine", se.AdvancedSearchEngine(), raising=False)
    monkeypatch.setattr(wa.cache, "is_enabled", False, raising=False)
    # המשתמש הרגיל לא נחסם במגבלה הגורפת של Flask-Limiter: העמוד לבדו מבקש עשרות קבצים סטטיים.
    monkeypatch.setattr(wa, "_RATE_LIMIT_EXEMPT_USER_IDS", set(wa._RATE_LIMIT_EXEMPT_USER_IDS) | {REGULAR_USER})
    return database


def _session_cookie(server, user_id: int) -> str:
    """ה-cookie של משתמש: ``admin_live_server`` למשתמש 1, ולאחר — אותו ``SECRET_KEY``, דרך ``test_client``."""
    if user_id == 1:
        return server.session_cookie
    import webapp.app as wa

    with wa.app.test_client() as client:
        with client.session_transaction() as sess:
            sess["user_id"] = user_id
            sess["user_data"] = {"id": user_id, "is_admin": False, "is_premium": False}
        return client.get_cookie("session").value


@contextlib.contextmanager
def files_page(server, executable, user_id: int = 1, block: tuple = ()):
    """``block`` — כתובות בעמוד שנקטעות, כמו קובץ סקריפט שלא נטען."""
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=executable) if executable else pw.chromium.launch()
        except PlaywrightError as exc:  # pragma: no cover - תלוי בסביבה
            pytest.skip(f"אין Chromium זמין: {exc}")
        try:
            context = browser.new_context(viewport=TABLET, device_scale_factor=1, locale="he-IL")
            context.add_cookies([{"name": "session", "value": _session_cookie(server, user_id),
                                  "domain": "127.0.0.1", "path": "/"}])
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("dialog", lambda dialog: (errors.append(f"dialog: {dialog.message}"), dialog.dismiss()))
            page.route("**/*", lambda route: route.abort()
                       if urlsplit(route.request.url).hostname != "127.0.0.1" else route.continue_())
            for pattern in block:
                # נרשם אחרי הכלל הכללי, ולכן קודם לו: "they run in the order opposite to their registration"
                # (playwright 1.49.0, ``Route.fallback`` ב-``sync_api/_generated.py``).
                page.route(pattern, lambda route: route.abort())
            page.goto(f"{server.base_url}/files", wait_until="load")
            page.errors = errors
            yield page
        finally:
            browser.close()


def search(page, query: str, search_type: str = "content") -> None:
    page.select_option("#searchType", search_type)
    page.fill("#globalSearchInput", query)
    page.click("#searchBtn")


CARD = "[data-testid=\"file-result\"]"

#: מצב הכרטיס של קובץ: האם מרונדר, מה מסומן, והאם ההתאמה הראשונה בתוך החלון המכווץ.
CARD_STATE_JS = """(name) => {
  const card = [...document.querySelectorAll('[data-testid="file-result"]')]
    .find((c) => c.querySelector('.file-name') && c.querySelector('.file-name').textContent === name);
  if (!card) return {missing: true};
  const body = card.querySelector('[data-rendered-body]');
  const marks = [...card.querySelectorAll('.global-search-highlight')].map((m) => m.textContent);
  const source = card.querySelector('[data-excerpt-source]');
  const rendered = !!(body && body.querySelector('p, table, .admonition, details, h1, h2'));
  const clip = card.querySelector('[data-rendered-clip]');
  const hit = card.querySelector('[data-excerpt-hit]');
  let hitInClip = null;
  if (hit && clip) {
    const h = hit.getBoundingClientRect(); const c = clip.getBoundingClientRect();
    hitInClip = h.height > 0 && h.top >= c.top - 1 && h.bottom <= c.bottom + 1;
  }
  const heading = card.querySelector('[data-excerpt-heading]');
  const noteEl = card.querySelector('[data-excerpt-note]:not([hidden])');
  return {
    ok: marks.length > 0 || !!source, rendered, source: !!source, marks,
    hitInClip, collapsed: !!(clip && clip.classList.contains('is-collapsed')),
    scrolled: clip ? clip.scrollTop : null, hasAbove: !!(clip && clip.classList.contains('has-above')),
    heading: heading && !heading.hidden ? heading.textContent : null,
    tableText: body && body.querySelector('table') ? body.querySelector('table').textContent : null,
    code: card.querySelector('[data-excerpt-code]') ? card.querySelector('[data-excerpt-code]').textContent : null,
    note: noteEl ? noteEl.textContent : null,
    noteShown: noteEl ? !noteEl.closest('[data-rendered-clip]') && noteEl.getClientRects().length > 0 : null,
    expand: !!(card.querySelector('[data-rendered-expand]') && !card.querySelector('[data-rendered-expand]').hidden),
  };
}"""


def card_state(page, name: str) -> dict:
    return poll(page, CARD_STATE_JS, f"הכרטיס של {name} מוכן", name)


def test_a_regular_user_gets_a_rendered_card_and_the_match_is_visible_in_the_collapsed_window(
        searchable, admin_live_server, chromium_executable):
    with files_page(admin_live_server, chromium_executable, user_id=REGULAR_USER) as page:
        assert page.locator('#searchType option[value="docs"]').count() == 0, "משתמש רגיל קיבל את \"תיעוד\""
        search(page, "שורה 150")
        state = card_state(page, "table.md")
        assert not page.errors, page.errors
    assert state["rendered"] and not state["source"], state
    assert state["marks"] == ["שורה 150"], state
    assert state["collapsed"] and state["scrolled"] > 0 and state["hasAbove"], state
    assert state["hitInClip"] is True, "ההתאמה מחוץ לחלון המכווץ"
    assert ":::" not in state["tableText"], "שורת הסגירה של הקופסה נבלעה בטבלה"
    assert state["heading"] == "טבלת ערכים", "הכותרת של הסעיף מוצגת עם סימני Markdown"


def test_a_match_in_a_link_address_shows_the_source(searchable, admin_live_server, chromium_executable):
    with files_page(admin_live_server, chromium_executable) as page:
        search(page, "zzqqurl")
        state = card_state(page, "link.md")
        assert not page.errors, page.errors
    assert state["source"] and state["marks"] == ["zzqqurl"], state


def test_a_match_in_a_closed_details_block_opens_it(searchable, admin_live_server, chromium_executable):
    with files_page(admin_live_server, chromium_executable) as page:
        search(page, "החבויה")
        state = card_state(page, "details.md")
        opened = page.evaluate(
            "() => [...document.querySelectorAll('[data-rendered-body] details')].map((d) => d.open)")
        assert not page.errors, page.errors
    assert not state["source"] and state["marks"] == ["החבויה"], state
    assert opened == [True], opened


def test_an_emoji_before_the_match_does_not_move_the_mark(searchable, admin_live_server, chromium_executable):
    with files_page(admin_live_server, chromium_executable) as page:
        search(page, "עולם")
        state = card_state(page, "emoji.md")
        assert not page.errors, page.errors
    assert state["marks"] == ["עולם"], state


def test_a_text_search_marks_whole_words_only(searchable, admin_live_server, chromium_executable):
    """``port`` מסומן כמילה, וכחלק של השם ``port_number`` — ולא בתוך ``report``."""
    with files_page(admin_live_server, chromium_executable) as page:
        search(page, "port", "text")
        state = card_state(page, "words.md")
        marked_words = page.evaluate("""() => [...document.querySelectorAll(
              '[data-testid="file-result"] .global-search-highlight')]
            .map((m) => (m.previousSibling ? m.previousSibling.textContent.slice(-3) : '')
              + '[' + m.textContent + ']')""")
        assert not page.errors, page.errors
    assert state["marks"] == ["port", "port"], (state, marked_words)
    assert not any(word.endswith("re[port]") for word in marked_words), marked_words


def test_an_anchor_outside_the_excerpt_leads_to_the_document(searchable, admin_live_server, chromium_executable):
    with files_page(admin_live_server, chromium_executable) as page:
        search(page, "הסעיף האחר")
        card_state(page, "anchor.md")
        link = page.evaluate("""() => { const a = [...document.querySelectorAll('[data-rendered-body] a')]
            .find((el) => el.textContent.includes('הסעיף האחר'));
            return a && {href: a.getAttribute('href'), target: a.target, rel: a.rel}; }""")
        file_id = page.evaluate("""() => [...document.querySelectorAll('[data-testid="file-result"] .file-name')]
            .find((el) => el.textContent === 'anchor.md').getAttribute('href').split('/').pop()""")
        assert not page.errors, page.errors
    assert link["href"].startswith(f"/md/{file_id}#"), link
    assert link["target"] == "_blank" and link["rel"] == "noopener noreferrer", link


def test_a_code_file_gets_whole_lines_with_the_match_marked(searchable, admin_live_server, chromium_executable):
    with files_page(admin_live_server, chromium_executable) as page:
        search(page, "needle_func")
        state = card_state(page, "far.py")
        assert not page.errors, page.errors
    assert "def needle_func():" in state["code"].split("\n"), state
    assert state["marks"] == ["needle_func"], state


def test_a_source_excerpt_in_the_first_search_is_collapsed_at_the_match(
        searchable, admin_live_server, chromium_executable):
    """בחיפוש הראשון המכל של התוצאות מוסתר (``display: none``). קטע של מקור ממולא מיד, ונמדד מיד — ועד התיקון זה קרה
    לפני שהמכל נחשף: כל גובה היה אפס, הקטע נפתח כולו בלי כפתור ההרחבה, ושום התאמה לא סומנה כזו שהחלון זז אליה."""
    with files_page(admin_live_server, chromium_executable) as page:
        search(page, "zzsrcmark")
        state = card_state(page, "old_mac.md")
        assert not page.errors, page.errors
    assert state["source"] and state["marks"] == ["zzsrcmark"], state
    assert state["collapsed"] and state["expand"], state
    assert state["hitInClip"] is True and state["scrolled"] > 0, state


def test_without_the_renderer_the_card_shows_the_marked_source_with_a_note(
        searchable, admin_live_server, chromium_executable):
    """כשהרינדור לא נטען, הכרטיס מציג את המקור עם הודעה. עד התיקון המקור הוצג בלי סימון, והחלון נשאר בראש הקטע — כאן
    שורה 150 של טבלה ארוכה, הרחק מתחת לחלון המכווץ."""
    with files_page(admin_live_server, chromium_executable, block=("**/static/js/live-preview.js*",)) as page:
        search(page, "שורה 150")
        state = card_state(page, "table.md")
        assert not page.errors, page.errors
    assert state["note"] == "התצוגה המעוצבת לא נטענה, ולכן מוצג המקור.", state
    # ההודעה מחוץ לחלון שנגלל אל ההתאמה — בתוכו היא הייתה בראש הגוף, ומוסתרת אחרי הגלילה.
    assert state["noteShown"] is True, state
    assert state["source"] and state["marks"] == ["שורה 150"], state
    assert state["hitInClip"] is True and state["scrolled"] > 0, state


def test_the_same_explicit_anchor_in_two_cards_stays_in_its_own_card(
        searchable, admin_live_server, chromium_executable):
    """``<a id="zzsame">`` בשני קבצים. העוגן נכנס לעמוד ב-``enhance``, אחרי שהמזהים של הכרטיס קיבלו קידומת, ו-
    ``enhance`` בודק מזהה תפוס בכל העמוד. עד התיקון העוגן נכנס רק לכרטיס הראשון, והקישור בשני הוביל ממנו החוצה."""
    with files_page(admin_live_server, chromium_executable) as page:
        search(page, "zzanch")
        card_state(page, "anchor_a.md")
        card_state(page, "anchor_b.md")
        links = page.evaluate("""() => ['anchor_a.md', 'anchor_b.md'].map((name) => {
            const card = [...document.querySelectorAll('[data-testid="file-result"]')]
              .find((c) => c.querySelector('.file-name').textContent === name);
            const a = [...card.querySelectorAll('[data-rendered-body] a')].find((el) => el.textContent === 'קפיצה');
            const href = a.getAttribute('href');
            const target = href.startsWith('#') ? document.getElementById(href.slice(1)) : null;
            return {href, inOwnCard: !!(target && card.contains(target))};
          })""")
        assert not page.errors, page.errors
    assert all(link["href"].startswith("#") and link["inOwnCard"] for link in links), links
    assert links[0]["href"] != links[1]["href"], links


def test_a_result_without_an_excerpt_says_so(searchable, admin_live_server, chromium_executable):
    """קובץ ריק שנמצא לפי השם: אין ממה לבנות קטע (``excerpt`` הוא ``null``). עד התיקון הכרטיס הציג תיבת קוד ריקה."""
    with files_page(admin_live_server, chromium_executable) as page:
        search(page, "zzemptyname", "fuzzy")
        state = poll(page, """() => {
            const card = [...document.querySelectorAll('[data-testid="file-result"]')]
              .find((c) => c.querySelector('.file-name')
                && c.querySelector('.file-name').textContent === 'zzemptyname.md');
            if (!card) return null;
            const none = card.querySelector('[data-excerpt-none]');
            return {ok: true, none: none && none.textContent, dir: none && getComputedStyle(none).direction,
                    code: !!card.querySelector('[data-excerpt-code]'),
                    href: card.querySelector('.file-name').getAttribute('href')};
          }""", "הכרטיס של zzemptyname.md מוכן")
        assert not page.errors, page.errors
    assert state["none"] == "אין קטע להצגה." and state["dir"] == "rtl" and not state["code"], state
    # בלי קטע אין הכרעה מהשרת שהקובץ הוא Markdown (``excerpt.kind``), והשם מוביל לתצוגת הקוד — הכרעת המשתמש.
    assert state["href"].startswith("/file/"), state


NAME_HREF_JS = """(name) => {
  const card = [...document.querySelectorAll('[data-testid="file-result"]')]
    .find((c) => c.querySelector('.file-name') && c.querySelector('.file-name').textContent === name);
  const link = card && card.querySelector('.file-name');
  return link ? {ok: true, href: link.getAttribute('href'), target: link.target} : null;
}"""


def test_the_name_of_a_markdown_file_opens_the_rendered_view(searchable, admin_live_server, chromium_executable):
    """שם הקובץ בכרטיס: קובץ Markdown — התצוגה המרונדרת (``/md/<id>``), כל קובץ אחר — תצוגת הקוד (``/file/<id>``).
    ההכרעה מהשרת, ב-``excerpt.kind``. עד השינוי כל שם הוביל ל-``/file/``."""
    import re

    with files_page(admin_live_server, chromium_executable) as page:
        search(page, "zzanch")
        card_state(page, "anchor_a.md")
        markdown_link = poll(page, NAME_HREF_JS, "הקישור של anchor_a.md", "anchor_a.md")
        search(page, "needle_func")
        card_state(page, "far.py")
        code_link = poll(page, NAME_HREF_JS, "הקישור של far.py", "far.py")
        assert not page.errors, page.errors
    assert re.fullmatch(r"/md/[0-9a-f]{24}", markdown_link["href"]), markdown_link
    assert re.fullmatch(r"/file/[0-9a-f]{24}", code_link["href"]), code_link
    assert markdown_link["target"] == code_link["target"] == "_blank"
