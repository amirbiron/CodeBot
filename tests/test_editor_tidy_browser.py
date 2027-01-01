""""תעשה סדר" בעורך הציבורי, בדפדפן אמיתי: הכפתור בסרגל, כל מצב של החלון, ההחלפה בעורך ו"שחזר".

**למה בדפדפן.** ההחלפה קורית ב-CodeMirror, ההיסטוריה של "בטל" היא שלו, הפוקוס וה-Escape הם של ``<dialog>``, והעותק של
"שחזר" ב-``sessionStorage`` של טאב. ההכרעות עצמן, בלי דפדפן — ``tests/editor-tidy.test.js``; השרת — ``tests/test_editor_tidy_route.py``.

**איך העמוד מוגש.** האפליקציה האמיתית, משרת HTTP מקומי ולא דרך ``route`` של Playwright: המכסה של אורח היא עוגייה, ורק
תשובה אמיתית שומרת אותה בדפדפן. המודל והמסד מדומים, ובקשה לאתר חיצוני נחסמת.

מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``).
"""

from __future__ import annotations

import itertools
import re
import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

from _browser_harness import poll  # noqa: E402
from _editor_themes import DARK_THEME, LIGHT_THEME, editor_theme_store  # noqa: E402
from _fake_mongo import FakeDB  # noqa: E402

from services import editor_tidy_service as svc  # noqa: E402
from services.editor_ai_quota import (  # noqa: E402
    GUEST_DAILY_LIMIT, GUESTS_DAILY_LIMIT, USER_DAILY_LIMIT, count_user_use, take_guest_call,
)
from services.llm_call import ModelAnswer  # noqa: E402
from services.styled_export_service import EXPORT_PRESETS  # noqa: E402

MEMBER, ADMIN = 42, 1
#: רווחים בקצוות, טאב, אימוג'י, תו כיווניות ושורות ריקות בסוף — מה שהחלפה לא מדויקת הייתה מאבדת.
MESSY = "  פגישה עם דנה 😀\n\n\tדיברנו על תקציב  \n\u200fסוף\n\n"
TIDY = "# פגישה עם דנה\n\n- תקציב\n"
_ADDRESSES = itertools.count(1)

BLOCK_SESSION_STORAGE = (
    "Object.defineProperty(window, 'sessionStorage', { get() { throw new DOMException('blocked', 'SecurityError'); } });"
)

#: הניגודיות של אלמנט מול מה שמצויר מתחתיו: הרקעים של כל האבות מצוירים זה על זה ב-canvas, ואחריהם צבע הטקסט. רקע של
#: העמוד הוא גרדיאנט ולא צבע, ולכן החישוב חוזר לכל צבע שלו, והתשובה היא הנמוכה שבהן.
CONTRAST = """
(selector) => {
  const el = document.querySelector(selector);
  const ctx = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
  const paint = (color) => { ctx.fillStyle = color; ctx.fillRect(0, 0, 1, 1); return [...ctx.getImageData(0, 0, 1, 1).data]; };
  const chain = [];
  for (let e = el; e; e = e.parentElement) chain.unshift(getComputedStyle(e));
  const stops = getComputedStyle(document.body).backgroundImage.match(/(rgba?|color)\\([^)]*\\)/g) || ['#fff'];
  const lum = (c) => { const [r, g, b] = c.slice(0, 3).map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  return Math.min(...stops.map((stop) => {
    paint('#fff');
    let bg = paint(stop);
    chain.forEach((style) => { bg = paint(style.backgroundColor); });
    const [hi, lo] = [lum(paint(chain.at(-1).color)), lum(bg)].sort((a, b) => b - a);
    return (hi + 0.05) / (lo + 0.05);
  }));
}
"""


class Model:
    """המודל המדומה: ``answers`` — התשובות לפי הסדר, והאחרונה חוזרת. ``gate`` — סגור כשהבדיקה רוצה לתפוס אותו באמצע."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.calls: list[str] = []
        self.answers = [ModelAnswer(TIDY, "stop")]
        self.gate = threading.Event()
        self.gate.set()
        self.finished = threading.Semaphore(0)

    def __call__(self, _settings, messages, *_args, **_kwargs):
        self.calls.append(messages[-1]["content"])
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        assert self.gate.wait(20), "הבדיקה לא שחררה את המודל"
        self.finished.release()
        return answer


@pytest.fixture(scope="module")
def site(chromium_executable):
    import webapp.app as wa
    from werkzeug.serving import make_server

    # הצבעים של הייצוא, ולא המדומים: הבדיקות כאן מודדות ניגודיות
    themes = editor_theme_store(
        {**DARK_THEME, "colors": EXPORT_PRESETS["everforest-dark"]["variables"]},
        {**LIGHT_THEME, "colors": EXPORT_PRESETS["pen-paper-coffee"]["variables"]},
    )
    state = SimpleNamespace(model=Model(), db=FakeDB())
    with pytest.MonkeyPatch.context() as patch:
        for name, value in (("API_KEY", "k"), ("BASE_URL", "https://llm.example.test/v1"), ("MODEL", "m")):
            patch.setenv(f"EDITOR_TIDY_{name}", value)
        patch.setattr(wa, "_get_shared_theme_cached", themes)
        patch.setattr(wa, "get_db", lambda: state.db)
        patch.setattr(wa, "is_admin", lambda uid: uid == ADMIN)
        patch.setattr(svc, "deadline_enforceable", lambda: True)
        patch.setattr(svc.llm_call, "call_model_answer", lambda *a, **k: state.model(*a, **k))
        httpd = make_server("127.0.0.1", 0, wa.app, threaded=True)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                try:
                    b = pw.chromium.launch(**({"executable_path": chromium_executable} if chromium_executable else {}))
                except Exception as exc:  # כשל חולף בהרמה, אחרי שהשער כבר אמר שיש דפדפן
                    pytest.skip(f"Chromium לא עלה: {exc}")
                state.browser, state.app, state.base = b, wa.app, f"http://127.0.0.1:{httpd.server_port}"
                try:
                    yield state
                finally:
                    b.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)


class Visitor:
    """גולש אחד: הקשר דפדפן עם כתובת משלו, הבקשות ששלח, והשגיאות. ``user_id`` — מחובר."""

    def __init__(self, site, *, user_id=None, width=1180, height=820, init=None, color_scheme="dark"):
        self.site = site
        n = next(_ADDRESSES)
        address = f"198.51.{n >> 8 & 255}.{n & 255}"
        self.ctx = site.browser.new_context(
            viewport={"width": width, "height": height}, locale="he-IL", color_scheme=color_scheme,
            extra_http_headers={"CF-Connecting-IP": address, "X-Forwarded-For": address},
        )
        if user_id is not None:
            signed = site.app.session_interface.get_signing_serializer(site.app).dumps(
                {"user_id": user_id, "user_data": {"id": user_id, "first_name": "דנה"}})
            self.ctx.add_cookies([{"name": site.app.config["SESSION_COOKIE_NAME"], "value": signed, "url": site.base}])
        if init:
            self.ctx.add_init_script(init)
        self.requests: list[tuple[str, str]] = []
        self.errors: list[str] = []
        self.ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(site.base) else route.abort())
        self.page = self.new_page()

    def new_page(self, text=MESSY):
        page = self.ctx.new_page()
        page.set_default_timeout(10_000)
        page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        page.on("dialog", lambda dialog: dialog.accept())
        page.on("request", lambda r: self.requests.append((r.method, r.url.removeprefix(self.site.base))))
        page.goto(self.site.base + "/markdown-editor")
        page.wait_for_selector(".cm-editor")
        if text is not None:
            self.write(text, page)
        return page

    def write(self, text, page=None):
        (page or self.page).evaluate("(t) => window.editorManager.setEditorContent(t)", text)

    def text(self, page=None):
        return (page or self.page).evaluate("() => window.editorManager.getEditorContent()")

    def open(self):
        self.page.click("[data-tidy-open]")
        return self.dialog()

    def dialog(self):
        """מה שהגולש רואה בחלון: רק מה שגלוי. ``None`` כשהוא סגור."""
        return self.page.evaluate("""() => {
          const dialog = document.getElementById('editorTidyDialog');
          if (!dialog.open) return null;
          const shown = (name) => {
            const el = dialog.querySelector(`[data-tidy-${name}]`);
            return el.checkVisibility() ? el.innerText.trim() : null;
          };
          return Object.fromEntries(['lead', 'note', 'thinking', 'primary', 'login', 'remaining'].map((n) => [n, shown(n)])
            .filter(([, v]) => v !== null));
        }""")

    def press(self):
        self.page.click("[data-tidy-primary]")

    def wait_dialog(self, lead):
        poll(self.page, "(lead) => document.querySelector('[data-tidy-lead]').innerText.trim() === lead"
                        " || document.querySelector('[data-tidy-lead]').innerText", f"המצב {lead!r}", lead)

    def wait_closed(self):
        poll(self.page, "() => !document.getElementById('editorTidyDialog').open", "החלון נסגר")

    def tidy(self):
        """סידור מהפתיחה ועד שהשימוש נספר."""
        assert self.open()["primary"] == "סדר את הטקסט"
        with self.page.expect_response("**/api/markdown-editor/ai-use"):
            self.press()
        self.wait_closed()

    def notice(self, page=None):
        return (page or self.page).is_visible("[data-editor-restore]")

    def restore(self, page=None):
        (page or self.page).click("[data-editor-restore-action=restore]")

    def focused(self, selector):
        return self.page.evaluate("(s) => document.activeElement === document.querySelector(s)", selector)

    def posts(self):
        return [path for method, path in self.requests if method == "POST"]


@pytest.fixture
def visit(site):
    site.model.reset()
    site.db = FakeDB()
    visitors: list[Visitor] = []

    def make(**kwargs):
        visitors.append(Visitor(site, **kwargs))
        return visitors[-1]

    yield make
    site.model.gate.set()
    for v in visitors:
        v.ctx.close()
    assert [e for v in visitors for e in v.errors] == []


# ---------------------------------------------------------------------------
# הסרגל
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("width,height", [(1280, 900), (1180, 820), (820, 1180)])
def test_the_button_follows_the_alerts_with_a_wide_gap(visit, width, height):
    v = visit(width=width, height=height)
    boxes = v.page.evaluate("""() => {
      const box = (s) => document.querySelector(s).getBoundingClientRect().toJSON();
      return {alerts: box('[data-md-action="toggle-submenu"]'), tidy: box('[data-tidy-open]'),
              rem: parseFloat(getComputedStyle(document.documentElement).fontSize)};
    }""")
    assert abs(boxes["tidy"]["top"] - boxes["alerts"]["top"]) < 1 and abs(boxes["tidy"]["bottom"] - boxes["alerts"]["bottom"]) < 1, boxes
    # RTL: הכפתור משמאל ל"התראות"
    assert abs(boxes["alerts"]["left"] - boxes["tidy"]["right"] - 1.25 * boxes["rem"]) < 1, boxes


@pytest.mark.parametrize("width", [390, 320])
def test_on_a_narrow_screen_the_button_is_whole_and_the_page_does_not_scroll_sideways(visit, width):
    v = visit(width=width, height=844)
    button = v.page.locator("[data-tidy-open]")
    button.scroll_into_view_if_needed()
    box = button.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= width, box
    assert v.page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
    assert v.page.evaluate("() => document.querySelector('[data-tidy-open] .item-label').checkVisibility()")
    v.open()
    dialog = v.page.locator("#editorTidyDialog").bounding_box()
    assert dialog["x"] >= 0 and dialog["x"] + dialog["width"] <= width, dialog


def test_the_open_alerts_menu_closes_with_the_click(visit):
    v = visit()
    v.page.click('[data-md-action="toggle-submenu"]')
    assert v.page.is_visible(".md-toolbar-submenu [data-md-insert='alert:note']")
    v.open()
    poll(v.page, "() => !document.querySelector('.md-toolbar-submenu').checkVisibility({visibilityProperty: true})", "התפריט נסגר")


# ---------------------------------------------------------------------------
# מה החלון אומר
# ---------------------------------------------------------------------------


def test_the_opening_state_follows_the_text(visit):
    v = visit()
    assert v.open() == {
        "lead": "הסוכן יסדר את הטקסט שלך ותקבל את אותו התוכן בעיצוב מסודר ונוח לקריאה",
        "note": "תוכל עדיין לשחזר לתוכן המקורי שלך בלחיצה",
        "primary": "סדר את הטקסט",
        "remaining": f"נשארו {GUEST_DAILY_LIMIT} מתוך {GUEST_DAILY_LIMIT} להיום",
    }
    assert v.focused("[data-tidy-primary]")
    v.page.keyboard.press("Escape")
    assert v.dialog() is None and v.focused("[data-tidy-open]")

    v.write(" \n\n")
    assert v.open() == {"lead": "אין מה לסדר עדיין. כתבו טקסט בעורך.", "primary": "חזרה לעורך"}
    v.press()
    assert v.dialog() is None

    # תו אחד מעל התקרה, ובאימוג'ים: ב-JS כל אחד מהם הוא שניים
    v.write("😀" * (svc.MAX_TEXT_CHARS + 1))
    assert v.open() == {
        "lead": "הטקסט ארוך מדי לפעם אחת",
        "note": "יש כאן 6,001 תווים, ואפשר עד 6,000 בכל פעם. מקצרים את הטקסט ומנסים שוב. השימוש לא נספר.",
        "primary": "חזרה לטקסט",
    }
    v.press()
    v.write("😀" * svc.MAX_TEXT_CHARS)
    assert v.open()["primary"] == "סדר את הטקסט"
    assert v.posts() == [] and v.site.model.calls == []


def test_a_member_sees_five_and_an_admin_sees_no_number(visit):
    assert visit(user_id=MEMBER).open()["remaining"] == f"נשארו {USER_DAILY_LIMIT} מתוך {USER_DAILY_LIMIT} להיום"
    assert "remaining" not in visit(user_id=ADMIN).open()


def test_a_run_replaces_the_text_and_counts_one_use(visit):
    v = visit()
    v.site.model.gate.clear()
    v.open()
    v.press()
    running = v.dialog()
    assert list(running) == ["thinking"] and running["thinking"].startswith("מסדר"), running
    assert v.focused("[data-agent-dialog-close]"), "✕ מבטל, ולכן הוא מה שמקבל את הפוקוס"
    with v.page.expect_response("**/api/markdown-editor/ai-use"):
        v.site.model.gate.set()
    v.wait_closed()
    assert v.text().strip() == TIDY.strip()
    assert v.focused("[data-tidy-open]") and v.notice()
    # ההודעה עם "שחזר" היא רכיב משלה, ולא שורת הסטטוס של העמוד
    assert v.page.evaluate("() => !document.querySelector('[data-md-editor-status]').contains(document.querySelector('[data-editor-restore]'))")
    assert v.posts() == ["/api/markdown-editor/tidy", "/api/markdown-editor/ai-use"]
    assert len(v.site.model.calls) == 1 and MESSY.strip() in v.site.model.calls[0]
    assert v.open()["remaining"] == "נשארו 2 מתוך 3 להיום"
    v.page.reload()
    v.page.wait_for_selector(".cm-editor")
    assert v.open()["remaining"] == "נשארו 2 מתוך 3 להיום"


def test_a_cut_answer_replaces_nothing_and_the_next_try_works(visit):
    v = visit()
    v.site.model.answers = [ModelAnswer("# פגישה עם", "length"), ModelAnswer(TIDY, "stop")]
    v.open()
    v.press()
    v.wait_dialog("לא הצלחנו לסדר כרגע")
    assert v.dialog() == {
        "lead": "לא הצלחנו לסדר כרגע",
        "note": "הטקסט שלך נשאר כמו שהיה, והשימוש לא נספר.",
        "primary": "נסה שוב",
    }
    assert v.focused("[data-tidy-primary]")
    assert v.text() == MESSY and not v.notice()
    with v.page.expect_response("**/api/markdown-editor/ai-use"):
        v.press()
    v.wait_closed()
    assert v.text() != MESSY and v.open()["remaining"] == "נשארו 2 מתוך 3 להיום"


def test_a_lost_connection_is_a_failure_and_not_an_endless_wait(visit):
    v = visit()
    v.page.route("**/api/markdown-editor/tidy", lambda route: route.abort())
    v.open()
    v.press()
    v.wait_dialog("לא הצלחנו לסדר כרגע")
    assert v.text() == MESSY and not v.notice()


def test_a_text_that_is_already_tidy_is_left_alone_with_the_copy_of_the_previous_one(visit):
    v = visit()
    v.tidy()
    tidied = v.text()
    v.site.model.answers = [ModelAnswer(svc.NO_CHANGES, "stop")]
    v.open()
    v.press()
    v.wait_dialog("הטקסט כבר מסודר, לא היה צורך בשינויים.")
    assert v.dialog() == {"lead": "הטקסט כבר מסודר, לא היה צורך בשינויים.", "primary": "סגור"}
    v.press()
    assert v.text() == tidied and v.notice()
    assert v.posts().count("/api/markdown-editor/ai-use") == 1
    assert v.open()["remaining"] == "נשארו 2 מתוך 3 להיום"
    v.page.keyboard.press("Escape")
    v.restore()
    assert v.text() == MESSY


def test_a_guest_who_used_all_three_is_offered_to_log_in(visit):
    v = visit()
    for _ in range(GUEST_DAILY_LIMIT):
        v.write(MESSY)
        v.tidy()
    assert v.open() == {
        "lead": "נגמרה לך המכסה היומית",
        "note": "ניצלת את 3 השימושים היומיים שלך כאורח.\nהתחברות חינמית מאפשרת עד 5 שימושים ביום.",
        "login": "התחברות באמצעות Telegram",
    }
    assert v.focused("[data-tidy-login]")
    v.page.click("[data-tidy-login]")
    v.page.wait_for_url(re.compile(r"/login\?next="))
    assert v.page.get_attribute("[data-telegram-login]", "data-auth-url") == "/auth/telegram?next=/markdown-editor"


def test_a_member_who_used_all_five_is_told_to_come_back_tomorrow(visit):
    v = visit(user_id=MEMBER)
    for left in range(USER_DAILY_LIMIT, 0, -1):
        v.write(MESSY)
        assert v.open()["remaining"] == f"נשארו {left} מתוך 5 להיום"
        v.page.keyboard.press("Escape")
        v.tidy()
    assert v.open() == {"lead": "ניצלת את 5 השימושים להיום", "note": "אפשר לחזור לכאן מחר.", "primary": "סגור"}


def test_uses_from_another_tab_are_known_only_at_the_click(visit):
    v = visit(user_id=MEMBER)
    other = visit(user_id=MEMBER)
    for _ in range(USER_DAILY_LIMIT):
        other.write(MESSY)
        other.tidy()
    calls = len(v.site.model.calls)
    assert v.open()["remaining"] == "נשארו 5 מתוך 5 להיום"
    v.press()
    v.wait_dialog("ניצלת את 5 השימושים להיום")
    assert len(v.site.model.calls) == calls and v.text() == MESSY


def _use_up_the_guests_share(site):
    now = datetime.now(timezone.utc)
    for i in range(GUESTS_DAILY_LIMIT):
        take_guest_call(site.db, f"203.0.{i}.1", "any", now)


def test_when_all_the_guests_used_their_share_a_guest_is_offered_to_log_in(visit, site):
    v = visit()
    _use_up_the_guests_share(site)
    v.open()
    v.press()
    v.wait_dialog("נגמרה המכסה היומית למשתמשים לא מחוברים")
    assert v.dialog() == {
        "lead": "נגמרה המכסה היומית למשתמשים לא מחוברים",
        "note": "מתחברים בחינם ומקבלים 5 שימושים ליום",
        "login": "התחברות באמצעות Telegram",
    }
    assert v.site.model.calls == [] and v.text() == MESSY


@pytest.mark.parametrize("close", ["Escape", "✕", "הרקע"])
def test_closing_in_the_middle_cancels_even_when_the_answer_arrives_later(visit, close):
    v = visit()
    v.site.model.gate.clear()
    v.open()
    v.press()
    poll(v.page, "() => !document.querySelector('[data-tidy-thinking]').hidden", "הסידור התחיל")
    poll_calls(v.site.model)
    if close == "Escape":
        v.page.keyboard.press("Escape")
    elif close == "✕":
        v.page.click("#editorTidyDialog [data-agent-dialog-close]")
    else:
        v.page.mouse.click(5, 5)
    assert v.dialog() is None and v.focused("[data-tidy-open]")
    v.site.model.gate.set()
    assert v.site.model.finished.acquire(timeout=10)
    v.page.wait_for_timeout(400)
    assert v.text() == MESSY and not v.notice()
    assert "/api/markdown-editor/ai-use" not in v.posts()
    # והכלי עובד שוב, מההתחלה ובלי שימוש שנספר
    assert v.open()["remaining"] == "נשארו 3 מתוך 3 להיום"


def test_an_answer_that_was_already_on_its_way_when_the_window_closed_replaces_nothing(visit):
    """הביטול של הבקשה לא תמיד מספיק: התשובה יכולה להגיע לדפדפן רגע לפניו. כאן הדפדפן מתעלם מהביטול, והתשובה מגיעה תמיד."""
    v = visit(init="""
      const realFetch = window.fetch;
      window.fetch = (url, options = {}) => {
        const { signal, ...rest } = options;
        const answered = realFetch(url, String(url).includes('/tidy') ? rest : options);
        if (String(url).includes('/tidy')) answered.then(() => { window.__answered = true; });
        return answered;
      };""")
    v.site.model.gate.clear()
    v.open()
    v.press()
    poll_calls(v.site.model)
    v.page.keyboard.press("Escape")
    v.site.model.gate.set()
    poll(v.page, "() => window.__answered === true", "התשובה הגיעה לדפדפן")
    v.page.wait_for_timeout(200)
    assert v.text() == MESSY and not v.notice()
    assert "/api/markdown-editor/ai-use" not in v.posts()


def test_a_text_that_changed_while_waiting_is_not_overwritten(visit):
    """החלון מודאלי, ולכן בדפדפן של היום זה לא קורה בהקלדה. כאן הטקסט משתנה מהקוד, כמו בדפדפן בלי ``showModal``."""
    v = visit()
    v.site.model.gate.clear()
    v.open()
    v.press()
    poll_calls(v.site.model)
    v.page.keyboard.type("הקלדה")
    assert v.text() == MESSY, "מאחורי החלון אי אפשר להקליד"
    v.write("טקסט חדש שנכתב בינתיים")
    v.site.model.gate.set()
    v.wait_dialog("לא הצלחנו לסדר כרגע")
    assert v.text() == "טקסט חדש שנכתב בינתיים" and not v.notice()
    assert "/api/markdown-editor/ai-use" not in v.posts()


def poll_calls(model):
    deadline = datetime.now(timezone.utc).timestamp() + 10
    while not model.calls:
        assert datetime.now(timezone.utc).timestamp() < deadline, "הבקשה לא הגיעה למודל"
        threading.Event().wait(0.05)


# ---------------------------------------------------------------------------
# "שחזר"
# ---------------------------------------------------------------------------


def test_restore_brings_back_every_character_and_undo_returns_to_the_tidied_text(visit):
    v = visit()
    v.tidy()
    tidied = v.text()
    v.restore()
    assert v.text() == MESSY and not v.notice()
    v.page.click(".btn-editor-undo")
    assert v.text() == tidied, "'בטל' מיד אחרי 'שחזר' מחזיר את הגרסה המסודרת"
    v.page.reload()
    v.page.wait_for_selector(".cm-editor")
    assert not v.notice(), "אחרי 'שחזר' לא נשאר עותק"


def test_a_restore_right_after_the_change_is_its_own_undo_step(visit):
    """ההיסטוריה של CodeMirror מאחדת שינויים שקרו תוך חצי שנייה. "שחזר" כאן נלחץ ברגע שההודעה עולה, ובלי ``userEvent``
    שלא מתאחד "בטל" היה מדלג על הגרסה המסודרת."""
    v = visit()
    v.page.evaluate("""() => {
      const notice = document.querySelector('[data-editor-restore]');
      new MutationObserver((_records, observer) => {
        observer.disconnect();
        window.__tidied = window.editorManager.getEditorContent();
        notice.querySelector('[data-editor-restore-action=restore]').click();
      }).observe(notice, { attributes: true, attributeFilter: ['hidden'] });
    }""")
    v.tidy()
    assert v.text() == MESSY
    v.page.click(".btn-editor-undo")
    assert v.text() == v.page.evaluate("() => window.__tidied") != MESSY


def test_restore_works_after_a_refresh(visit):
    v = visit()
    v.tidy()
    tidied = v.text()
    v.page.reload()
    v.page.wait_for_selector(".cm-editor")
    assert v.text() == tidied and v.notice()
    v.restore()
    assert v.text() == MESSY and not v.notice()


@pytest.mark.parametrize("act", ["[data-md-editor-action=clear]", "[data-md-editor-action=load-demo]", "[data-editor-restore-action=dismiss]"])
def test_clearing_loading_the_example_and_x_delete_the_copy(visit, act):
    v = visit()
    v.tidy()
    v.page.click(act)
    poll(v.page, "() => document.querySelector('[data-editor-restore]').hidden", "ההודעה נעלמה")
    v.page.reload()
    v.page.wait_for_selector(".cm-editor")
    assert not v.notice()
    assert v.page.evaluate("() => sessionStorage.length") == 0


def test_with_blocked_storage_restore_works_until_the_refresh(visit):
    v = visit(init=BLOCK_SESSION_STORAGE)
    v.tidy()
    v.restore()
    assert v.text() == MESSY and not v.notice()
    v.tidy()
    v.page.reload()
    v.page.wait_for_selector(".cm-editor")
    assert not v.notice()


def test_each_tab_restores_its_own_text(visit):
    v = visit()
    second = v.new_page(text="טקסט אחר לגמרי\nשורה")
    v.tidy()
    first, v.page = v.page, second
    v.tidy()
    v.restore()
    assert v.text() == "טקסט אחר לגמרי\nשורה"
    assert v.notice(first)
    v.restore(first)
    assert v.text(first) == MESSY


# ---------------------------------------------------------------------------
# העיצוב
# ---------------------------------------------------------------------------

#: הרווח האופקי, בכיוון הקריאה, בין הטקסט של אלמנט לבין אלמנט שאחריו. נמדד על הטקסט ולא על הקופסה: קופסה שנמתחת על שטח ריק
#: נוגעת בכפתור גם כשהטקסט רחוק ממנו.
GAP_AFTER_TEXT = """([text, next]) => {
  const range = document.createRange();
  range.selectNodeContents(document.querySelector(text));
  return range.getBoundingClientRect().left - document.querySelector(next).getBoundingClientRect().right;
}"""

#: איך הכפתור של המצב נראה: ראשי — מלא בדיו, ומשני — כל מילוי אחר. לפי הצבעים שמצוירים, ולא לפי המחלקה.
BUTTON_LOOK = """() => {
  const button = getComputedStyle(document.querySelector('[data-tidy-primary]'));
  return button.backgroundColor === getComputedStyle(document.querySelector('#editorTidyDialog')).color ? 'ראשי' : 'משני';
}"""


def _at_rest(v):
    """החלון בלי ריחוף ובלי פוקוס, שמשנים את הרקע של הכפתור, ואחרי שהמעברים נגמרו: ``dark-mode.css`` נותן לכל אלמנט
    ``transition`` של צבעים, ומדידה באמצע מעבר קוראת צבע ביניים."""
    v.page.mouse.move(0, 0)
    v.page.evaluate("() => document.activeElement.blur()")
    poll(v.page, """() => !document.getAnimations().some((a) => a.playState === 'running' && a.effect.target
      && document.getElementById('editorTidyDialog').contains(a.effect.target))""", "המעברים בחלון נגמרו")


def _look(v):
    _at_rest(v)
    return v.page.evaluate(BUTTON_LOOK)


@pytest.mark.parametrize("width", [1280, 360])
def test_the_notice_is_as_wide_as_its_content_and_the_button_is_next_to_the_text(visit, width):
    v = visit(width=width)
    v.tidy()
    v.page.wait_for_timeout(600)  # העלייה של ההודעה נגמרת
    box = v.page.locator("[data-editor-restore]").bounding_box()
    assert abs(v.page.evaluate(GAP_AFTER_TEXT, [".editor-restore__text", "[data-editor-restore-action=restore]"]) - 14) < 1.5
    assert abs(box["x"] - (width - box["x"] - box["width"])) < 1.5, ("במרכז", box)
    assert box["x"] >= 14 and box["width"] <= 332, box
    assert v.page.evaluate("() => document.querySelector('.editor-restore__text').getClientRects().length") == 1


def test_on_the_narrowest_screen_the_text_of_the_notice_wraps_and_the_buttons_keep_their_size(visit):
    v = visit(width=320, height=700)
    v.tidy()
    v.page.wait_for_timeout(600)
    sizes = v.page.evaluate("""() => {
      const h = (s) => document.querySelector(s).getBoundingClientRect();
      const [text, restore, dismiss, notice] = ['.editor-restore__text', '[data-editor-restore-action=restore]',
        '[data-editor-restore-action=dismiss]', '[data-editor-restore]'].map(h);
      return {text: text.height, restore: restore.height, dismiss: [dismiss.width, dismiss.height], label: restore.width,
              scroll: document.querySelector('[data-editor-restore-action=restore]').scrollWidth, right: notice.right, left: notice.left};
    }""")
    assert sizes["text"] > 30, ("שתי שורות", sizes)
    assert sizes["restore"] == 44 and sizes["dismiss"] == [44, 44] and sizes["scroll"] <= sizes["label"], sizes
    assert sizes["left"] >= 0 and sizes["right"] <= 320, sizes


def test_only_what_sends_the_text_is_a_primary_button(visit, site):
    """"סדר את הטקסט" ו"נסה שוב" ראשיים; כל כפתור שרק סוגר הוא משני."""
    looks = {}

    def note(v):
        looks[v.dialog()["primary"], v.dialog()["lead"]] = _look(v)

    v = visit()
    v.open()
    note(v)
    v.page.click("#editorTidyDialog [data-agent-dialog-close]")
    v.write(" ")
    v.open()
    note(v)
    v.press()
    v.write("א" * (svc.MAX_TEXT_CHARS + 1))
    v.open()
    note(v)
    v.press()
    v.write(MESSY)
    v.site.model.answers = [ModelAnswer("חתוך", "length"), ModelAnswer(svc.NO_CHANGES, "stop")]
    v.open()
    v.press()
    v.wait_dialog("לא הצלחנו לסדר כרגע")
    note(v)
    v.press()
    v.wait_dialog("הטקסט כבר מסודר, לא היה צורך בשינויים.")
    note(v)
    member = visit(user_id=MEMBER)
    now = datetime.now(timezone.utc)
    for _ in range(USER_DAILY_LIMIT):
        count_user_use(site.db, MEMBER, now)
    member.page.reload()
    member.page.wait_for_selector(".cm-editor")
    member.open()
    note(member)
    assert looks == {
        ("סדר את הטקסט", "הסוכן יסדר את הטקסט שלך ותקבל את אותו התוכן בעיצוב מסודר ונוח לקריאה"): "ראשי",
        ("חזרה לעורך", "אין מה לסדר עדיין. כתבו טקסט בעורך."): "משני",
        ("חזרה לטקסט", "הטקסט ארוך מדי לפעם אחת"): "משני",
        ("נסה שוב", "לא הצלחנו לסדר כרגע"): "ראשי",
        ("סגור", "הטקסט כבר מסודר, לא היה צורך בשינויים."): "משני",
        ("סגור", "ניצלת את 5 השימושים להיום"): "משני",
    }


def test_while_tidying_the_dots_are_off_the_word_and_the_empty_row_takes_no_space(visit):
    v = visit()
    v.site.model.gate.clear()
    v.open()
    v.press()
    poll(v.page, "() => !document.querySelector('[data-tidy-thinking]').hidden", "הסידור התחיל")
    assert abs(v.page.evaluate(GAP_AFTER_TEXT, [".agent-thinking-label", ".agent-thinking-dots"]) - 8) < 1.5
    assert v.page.evaluate("() => document.querySelector('.editor-tidy-actions').checkVisibility()") is False
    row = v.page.locator("[data-tidy-thinking]").bounding_box()
    assert row["height"] == 46, row


def test_the_shadow_darkens_and_is_not_a_light_halo(visit):
    """הערכה כהה והדיו בהיר: צל שנגזר מהדיו היה הילה בהירה סביב החלון."""
    v = visit()
    v.open()
    shadow = v.page.evaluate("() => getComputedStyle(document.getElementById('editorTidyDialog')).boxShadow")
    assert shadow.startswith("rgba(0, 0, 0, "), shadow


def test_the_telegram_button_keeps_the_size_of_the_shared_primary(visit, site):
    """המידות החדשות הן של הכפתור של המצב. "התחברות באמצעות Telegram" נשאר במידות של המעטפת, כמו "צור סיכום"."""
    v = visit()
    _use_up_the_guests_share(site)
    v.open()
    v.press()
    v.wait_dialog("נגמרה המכסה היומית למשתמשים לא מחוברים")
    _at_rest(v)
    look = v.page.evaluate("""() => {
      const read = (el) => { const s = getComputedStyle(el); return [s.fontSize, s.fontWeight, s.padding, s.minHeight, s.backgroundColor, s.color]; };
      const plain = document.createElement('button');
      plain.className = 'agent-dialog-primary';
      document.querySelector('.editor-tidy-actions').append(plain);
      return {login: read(document.querySelector('[data-tidy-login]')), shared: read(plain),
              icon: !!document.querySelector('[data-tidy-login] .fa-telegram')};
    }""")
    assert look["login"][:2] == ["16px", "600"] and look["login"][2] == "8px 16px", look
    assert look["login"] == look["shared"] and look["icon"], look


def test_the_focus_ring_is_seen_on_both_buttons_and_on_x(visit):
    """הטבעת בצבע של הדיו ומחוץ לכפתור, ולכן היא נראית גם סביב הכפתור המלא, שבעצמו בדיו."""
    ring = """(s) => { const c = getComputedStyle(document.querySelector(s));
      return {shown: document.querySelector(s).matches(':focus-visible'), ring: [c.outlineStyle, c.outlineWidth, c.outlineOffset],
              ink: c.outlineColor === getComputedStyle(document.querySelector('.agent-surface')).color}; }"""
    expected = {"shown": True, "ring": ["solid", "2px", "2px"], "ink": True}
    v = visit()
    v.page.focus("[data-tidy-open]")
    v.page.keyboard.press("Enter")
    assert v.page.evaluate(ring, "[data-tidy-primary]") == expected, "הכפתור המלא"
    v.page.keyboard.press("Shift+Tab")
    assert v.page.evaluate(ring, "#editorTidyDialog [data-agent-dialog-close]") == expected, "✕"
    v.page.keyboard.press("Escape")
    v.write(" ")
    v.page.keyboard.press("Enter")
    assert v.dialog()["primary"] == "חזרה לעורך"
    assert v.page.evaluate(ring, "[data-tidy-primary]") == expected, "הכפתור השקט"
    v.page.keyboard.press("Escape")
    v.write(MESSY)
    v.tidy()
    v.page.focus("[data-editor-restore-action=restore]")
    v.page.keyboard.press("Tab")
    assert v.page.evaluate(ring, "[data-editor-restore-action=dismiss]") == expected, "✕ בהודעה"
    v.page.keyboard.press("Shift+Tab")
    assert v.page.evaluate(ring, "[data-editor-restore-action=restore]") == expected, "שחזר"


# ---------------------------------------------------------------------------
# קריאות
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("color_scheme", ["dark", "light"])
def test_every_text_is_readable_on_its_background(visit, site, color_scheme):
    v = visit(color_scheme=color_scheme)
    assert v.page.evaluate("() => document.documentElement.dataset.pageThemeMode") == color_scheme
    v.open()
    v.page.wait_for_timeout(600)  # הצמיחה של החלון נגמרת
    readings = {s: v.page.evaluate(CONTRAST, s) for s in ("[data-tidy-open]", "[data-tidy-lead]", "[data-tidy-note]", "[data-tidy-primary]", "[data-tidy-remaining]")}
    v.page.keyboard.press("Escape")
    v.write(" ")
    assert v.open()["primary"] == "חזרה לעורך"
    v.page.wait_for_timeout(600)
    readings["הכפתור השקט"] = v.page.evaluate(CONTRAST, "[data-tidy-primary]")
    v.press()
    v.write("א" * (svc.MAX_TEXT_CHARS + 1))
    v.open()
    v.page.wait_for_timeout(600)
    readings["הטקסט המעומעם"] = v.page.evaluate(CONTRAST, "[data-tidy-note]")
    v.press()
    v.write(MESSY)
    v.tidy()
    v.page.wait_for_timeout(600)
    readings.update({s: v.page.evaluate(CONTRAST, s) for s in (
        ".editor-restore__text", "[data-editor-restore-action=restore]", "[data-editor-restore-action=dismiss]")})
    _use_up_the_guests_share(site)
    v.open()
    v.press()
    v.wait_dialog("נגמרה המכסה היומית למשתמשים לא מחוברים")
    readings["[data-tidy-login]"] = v.page.evaluate(CONTRAST, "[data-tidy-login]")
    assert {s: round(r, 2) for s, r in readings.items() if r < 4.5} == {}, readings
