"""טעינה לפני עריכה ועדכון בזמן אמת של הפתקים — בכרומיום אמיתי, מול הראוטים האמיתיים של השרת.

**מה קרה.** סוכן עדכן פתק דרך ה-MCP; המשתמש נכנס לעריכה בלי לרענן, התיבה הציגה את הגרסה שלפני
העדכון, והשמירה האוטומטית שמרה אותה מעליו. השרת דווקא זיהה את הדריסה (409 על ``prev_updated_at``
ישן), אבל הלקוח שלח שוב את אותו טקסט עם האסימון שבתשובה.

**העמוד.** ``sticky-notes.js`` ו-``utils/visible-poll.js`` מהדיסק, בדפדפן אמיתי. כל בקשה ל-
``/api/sticky-notes/...`` עוברת ל-blueprint האמיתי (``webapp/sticky_notes_api.py``) דרך
``test_client`` של Flask, מול הדמה של המסד (``tests/_notes_mongo_fake.py``) — כך ש-409,
``?versions=1``, ``GET /note/<id>`` וההחלטה מה זז ב-``updated_at`` הם של השרת, לא של העתק.
**"עדכון מה-MCP" הוא כתיבה ישירה למסמך שבדמה**, כמו ש-``ProductionBackend.update_note`` כותב:
גוף חדש ו-``updated_at`` של עכשיו (ברזולוציה של המסד).

**הדגימה מופעלת מהבדיקה** (``_livePoll.pollNow()``) ולא בהמתנה של 15 שניות; ``test_the_poll_runs_*``
מודד את הקצב עצמו בשעון מדומה. **מה לא נבדק כאן:** מונגו אמיתי (``tests/test_sticky_notes_live_sync_api.py``
בודק את החיתוך מול ``bson``), ומכשיר מגע אמיתי.

מדולג כשאין Chromium.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

flask = pytest.importorskip("flask")
pytest.importorskip("playwright", reason="playwright אינו מותקן")
from playwright.sync_api import TimeoutError as PlaywrightTimeout  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _notes_mongo_fake import USER, make_client  # noqa: E402
# **הפיקסצ'רים של הדפדפן, ולא עותק שלהם** — כמו ב-``tests/test_sticky_md_tools_browser.py``.
from test_sticky_note_search_browser import browser, playwright_instance  # noqa: E402,F401

REPO_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = REPO_ROOT / "webapp" / "static"
MIME = {".js": "application/javascript", ".css": "text/css", ".svg": "image/svg+xml"}
#: כמו בתבניות: העיצוב של המנוע צמוד לפני ``sticky-notes.css`` (הבדיקה בתבניות ב-``tests/sticky-notes-target.test.js``).
STYLESHEETS = ("css/markdown-enhanced.css", "css/high-contrast.css", "css/dark-mode.css", "css/sticky-md-render.css",
               "css/sticky-notes.css")
SCRIPTS = ("js/admonition-icons.js", "js/utils/file-name.js", "js/utils/rtl-code.js", "js/utils/text-highlight.js",
           "js/utils/visible-poll.js", "js/code_tokens.bundle.js", "js/sticky-md-render.js", "js/utils/note-paper.js",
           "js/sticky-notes.js")

BOARD = "b" * 24
N1, N2, N3 = "1" * 24, "2" * 24, "3" * 24
T0 = dt.datetime(2026, 11, 14, 10, 0, 0, 123000, tzinfo=dt.timezone.utc)


def _doc(note_id, content, **extra):
    doc = {"_id": note_id, "user_id": USER, "board_id": BOARD, "content": content, "color": "yellow",
           "mode": "surface", "position_x": 40, "position_y": 40, "width": 360, "height": 260,
           "is_minimized": False, "created_at": T0, "updated_at": T0}
    doc.update(extra)
    return doc


def _stored_now():
    now = dt.datetime.now(dt.timezone.utc)
    return now.replace(microsecond=now.microsecond - now.microsecond % 1000)


#: משטח הלוח — האלמנט שהמנהל מקבל כ-``container``.
BOARD_HOST = '<div id="boardSurface" style="position:relative;min-height:600px"></div>'


def _sent_fields(req, path):
    """מה שבקשת שמירה נושאת, לכל פתק שבה: ``{מזהה: {שדה: ערך}}``. הגוף מפוענח מ-``content_b64`` — כלומר מה שהדף שלח,
    לפני שהשרת (או עצירה של הבדיקה) החליט מה לעשות איתו."""
    try:
        body = json.loads(req.post_data_buffer or b"null")
    except ValueError:
        return {}

    def fields(item):
        out = {k: v for k, v in item.items() if k not in ("id", "content_b64")}
        if "content_b64" in item:
            out["content"] = base64.b64decode(item["content_b64"]).decode("utf-8")
        return out

    if path.endswith("/batch"):
        updates = body.get("updates", []) if isinstance(body, dict) else []
        return {str(u.get("id")): fields(u) for u in updates if isinstance(u, dict)}
    return {path.rsplit("/", 1)[1]: fields(body)} if isinstance(body, dict) else {}


class LivePage:
    """עמוד אמיתי עם מנהל פתקים, שהבקשות שלו נענות מה-blueprint האמיתי מול הדמה."""

    def __init__(self, browser, client, manager_js, host_html=None, viewport=(1100, 760), context_opts=None,
                 before_goto=None, hold_list=False):
        host_html = host_html or BOARD_HOST
        self.client = client
        self.db = client.db
        # הפיקסצ'ר ``client`` סוגר כל עמוד שנפתח עליו — גם כשהבדיקה נכשלה לפני ``close``. עמוד שנשאר פתוח
        # ממשיך לשמור ולדגום, וה-``get_db`` של המודול כבר מוחלף לדמה של הבדיקה הבאה: השמירות שלו נוחתות
        # במסד של בדיקה אחרת, והיא נכשלת על תוכן שמעולם לא כתבה (נמדד בריצת הבקרה).
        self._closed = False
        self.requests: list[tuple[str, str]] = []
        #: מה שכל בקשת שמירה נשאה, לפי הסדר שבו יצאו מהדף — ``{מזהה פתק: {שדה: ערך}}`` לכל בקשה (``_sent_fields``).
        #: נרשם כשהבקשה מגיעה, גם אם היא נעצרת או נכשלת אחר כך: זו הראיה למה שהדף ניסה לכתוב.
        self.sent: list[dict] = []
        #: (שיטה, נתיב, סטטוס) של כל תשובה שה-blueprint החזיר — כולל 409 בתוך תשובה מרוכזת.
        self.answers: list[tuple[str, str, int]] = []
        self.fail_note_get = 0
        #: שמירות שהשרת **כותב**, והתשובה עליהן הולכת לאיבוד בדרך (חיבור שנקטע אחרי הכתיבה).
        self.drop_save_responses = 0
        #: רשימה מלאה (לא דגימה) שנעצרת עד ``release_list`` — לבדוק מה קורה לפני שהיא מגיעה.
        self.hold_list = hold_list
        self.held = []
        #: שמירות שנעצרות **לפני שהשרת רואה אותן**, עד ``release_saves`` — כדי לקבוע את הסדר שבו הוא מעבד אותן.
        self.hold_saves = False
        self.held_saves = []
        #: כמה שמירות נענות 503 בלי שהשרת כותב — שמירה שנכשלה.
        self.fail_saves = 0
        #: כמה שמירות נענות 400 בלי שהשרת כותב — דחייה סופית, שהלקוח אינו מנסה שוב.
        self.reject_saves = 0
        #: כמה בקשות של הרשימה המלאה של הלוח (לא דגימה) נענות 500.
        self.fail_list = 0
        #: כמה קריאות של פתק בודד נענות 429 עם ``Retry-After`` (בשניות) — ``(count, seconds)``.
        self.rate_limit_note_get = (0, 0)
        links = "\n".join(f'<link rel="stylesheet" href="/static/{s}">' for s in STYLESHEETS)
        tags = "\n".join(f'<script src="/static/{s}"></script>' for s in SCRIPTS)
        self.html = f"""<!doctype html><html dir="rtl" lang="he"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>* {{ margin:0; padding:0; box-sizing:border-box; }} body {{ font-family: sans-serif; }}</style>
{links}</head><body>{host_html}{tags}<script>{manager_js}</script></body></html>"""
        self.ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, **(context_opts or {}))
        client.pages.append(self)
        self.errors: list[str] = []
        self.console: list[tuple[str, str]] = []
        self._open_page(before_goto)

    def _open_page(self, before_goto=None):
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("console", lambda m: self.console.append((m.type, m.text)))
        self.page.route("**/*", self._serve)
        if before_goto:
            before_goto(self.page)
        self.page.goto("http://notes.test/page.html")

    def new_tab(self):
        """לשונית נוספת על אותו עמוד, **באותו context** — אותו ``localStorage`` — כמו לשונית שנייה באותו דפדפן.
        הבקשות שלה עוברות באותו ``_serve``, והלשונית הראשית (``self.page``) אינה מתחלפת."""
        page = self.ctx.new_page()
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("console", lambda m: self.console.append((m.type, m.text)))
        page.route("**/*", self._serve)
        page.goto("http://notes.test/page.html")
        return page

    def reopen(self):
        """סגירת הלשונית ופתיחה מחדש של אותו עמוד — **באותו context**, ולכן עם אותו ``localStorage``, כמו לשונית
        חדשה באותו דפדפן. ``page.close()`` בלי ``run_before_unload``: לשונית שנסגרת בטאבלט אינה מציגה את
        שאלת ``beforeunload``."""
        self.page.close()
        self._open_page()

    def _serve(self, route):
        req = route.request
        parts = urlsplit(req.url)
        path = parts.path
        if path == "/page.html":
            route.fulfill(status=200, content_type="text/html", body=self.html)
            return
        if path.startswith("/static/"):
            target = (STATIC_DIR / path[len("/static/"):]).resolve()
            if not target.is_file() or STATIC_DIR.resolve() not in target.parents:
                route.fulfill(status=404, body="")
                return
            route.fulfill(status=200, content_type=MIME.get(target.suffix, "text/plain"),
                          body=target.read_text(encoding="utf-8"))
            return
        if path.startswith("/api/sticky-notes/"):
            self.requests.append((req.method, path + (("?" + parts.query) if parts.query else "")))
            if self.fail_note_get and req.method == "GET" and path.startswith("/api/sticky-notes/note/"):
                self.fail_note_get -= 1
                route.fulfill(status=500, content_type="application/json", body='{"ok": false}')
                return
            if self.rate_limit_note_get[0] and req.method == "GET" and path.startswith("/api/sticky-notes/note/"):
                count, seconds = self.rate_limit_note_get
                self.rate_limit_note_get = (count - 1, seconds)
                route.fulfill(status=429, headers={"Content-Type": "application/json", "Retry-After": str(seconds)},
                              body='{"ok": false, "error": "rate_limited"}')
                return
            is_save = req.method in ("POST", "PUT") and (
                path.endswith("/batch") or (path.startswith("/api/sticky-notes/note/") and path.count("/") == 4))
            if is_save:
                self.sent.append(_sent_fields(req, path))
            if self.hold_saves and is_save:
                self.held_saves.append(route)
                return
            if self.fail_saves and is_save:
                self.fail_saves -= 1
                self.answers.append((req.method, path, 503))
                route.fulfill(status=503, content_type="application/json", body='{"ok": false}')
                return
            if self.reject_saves and is_save and req.method == "PUT":
                self.reject_saves -= 1
                self.answers.append((req.method, path, 400))
                route.fulfill(status=400, content_type="application/json", body='{"ok": false, "error": "invalid"}')
                return
            if (self.fail_list and req.method == "GET" and "versions=1" not in parts.query
                    and path.startswith("/api/sticky-notes/board/")):
                self.fail_list -= 1
                route.fulfill(status=500, content_type="application/json", body='{"ok": false}')
                return
            if (self.hold_list and req.method == "GET" and "versions=1" not in parts.query
                    and path.startswith("/api/sticky-notes/board/")):
                self.held.append(route)
                return
            if self.drop_save_responses and req.method in ("POST", "PUT") and (
                    path.endswith("/batch") or path.startswith("/api/sticky-notes/note/")):
                self.drop_save_responses -= 1
                self._answer(route, deliver=False)
                route.abort("connectionreset")
                return
            self._answer(route)
            return
        route.fulfill(status=404, body="")

    def _answer(self, route, deliver=True):
        req = route.request
        parts = urlsplit(req.url)
        path = parts.path
        if True:
            data = req.post_data_buffer if req.method in ("POST", "PUT") else None
            res = self.client.open(path, method=req.method, query_string=parts.query, data=data,
                                   headers={"Content-Type": req.headers.get("content-type", "application/json")})
            body = res.get_data()
            status = res.status_code
            if path.endswith("/batch") and status == 200:
                try:
                    status = max([status] + [int(r.get("status") or 200) for r in json.loads(body).get("results", [])])
                except (ValueError, AttributeError):
                    pass  # גוף שאינו תשובה מרוכזת — הסטטוס של הבקשה עצמה
            self.answers.append((req.method, path, status))
            if not deliver:
                return
            route.fulfill(status=res.status_code,
                          headers={"Content-Type": res.headers.get("Content-Type", "application/json")}, body=body)

    def release_list(self):
        held, self.held = self.held, []
        self.hold_list = False
        for route in held:
            self._answer(route)

    def release_saves(self, order=None, pause_ms=0):
        """השרת מעבד את השמירות שנעצרו — בסדר ``order`` (אינדקסים), או בסדר שבו הגיעו. ``pause_ms`` — המתנה
        אחרי כל אחת, כדי שהדפדפן יסיים לטפל בתשובה (כולל 409 והפיוס שאחריו) לפני שהבאה מעובדת."""
        held, self.held_saves = self.held_saves, []
        self.hold_saves = False
        for i in (order if order is not None else range(len(held))):
            self._answer(held[i])
            if pause_ms:
                self.page.wait_for_timeout(pause_ms)

    # --- השרת -----------------------------------------------------------

    def doc(self, note_id):
        return next(d for d in self.db.sticky_notes.docs if d["_id"] == note_id)

    def agent_writes(self, note_id, content):
        """כמו ``ProductionBackend.update_note`` של ה-MCP: גוף חדש ו-``updated_at`` של עכשיו."""
        d = self.doc(note_id)
        d["content"] = content
        d["updated_at"] = _stored_now()

    # --- הדפדפן ---------------------------------------------------------

    def sel(self, nid, inner=""):
        return f'.sticky-note[data-note-id="{nid}"] {inner}'.strip()

    def wait_note(self, nid):
        self.page.wait_for_function(
            """(nid) => { const n = document.querySelector(`.sticky-note[data-note-id="${nid}"]`);
                return !!n && n.getAnimations().every(a => a.playState === 'finished'); }""", arg=nid)

    def poll_now(self, page=None):
        """סבב דגימה אחד, וממתינים **שיסתיים** — בלי לחכות 15 שניות. ``page`` — לשונית אחרת (``new_tab``).

        הסיום נצפה: ``_livePollRun`` של המנהל נעטף (פעם אחת) במונה שעולה כשהסבב נגמר — אחרי הבקשה וכל
        הקריאות של הפתקים שהשתנו — ו-``wait_for_function`` ממתין שהמונה יעלה. ``pollNow`` כשסבב כבר באוויר
        אינו פותח סבב שני, ואז המונה עולה כשהסבב ההוא נגמר.
        """
        page = page or self.page
        before = page.evaluate("""() => {
            const mgr = window.__mgr;
            if (!mgr.__runCounted) {
              const run = mgr._livePollRun.bind(mgr);
              mgr._livePollRun = async (ctx) => {
                try { return await run(ctx); } finally { window.__pollRuns = (window.__pollRuns || 0) + 1; }
              };
              mgr.__runCounted = true;
            }
            const before = window.__pollRuns || 0;
            mgr._livePoll.pollNow();
            return before;
        }""")
        page.wait_for_function("(before) => (window.__pollRuns || 0) > before", arg=before, timeout=10_000)

    def textarea(self, nid):
        return self.page.eval_on_selector(self.sel(nid, ".sticky-note-content"), "e => e.value")

    def wait_saved(self, nid, expected, timeout_s=8.0):
        import time
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self.doc(nid)["content"] == expected:
                return
            self.page.wait_for_timeout(100)
        raise AssertionError(f"השרת לא קיבל את התוכן הצפוי: {self.doc(nid)['content']!r} במקום {expected!r}")

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.ctx.close()


BOARD_MANAGER = ("window.__mgr = new window.StickyNotesManager({ board: '%s', "
                 "container: document.getElementById('boardSurface'), anchorHost: null });" % BOARD)


@pytest.fixture
def client(monkeypatch):
    c = make_client(monkeypatch, flask)
    c.db.note_boards.docs.append({"_id": BOARD, "user_id": USER, "name": "לוח"})
    c.pages = []
    yield c
    # ראו ``LivePage.__init__``: עמוד שנשאר פתוח אחרי בדיקה שנכשלה היה כותב למסד של הבדיקה הבאה.
    for lp in c.pages:
        lp.close()


@pytest.fixture
def board(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, "גרסה ישנה"))
    lp = LivePage(browser, client, BOARD_MANAGER)
    lp.wait_note(N1)
    yield lp
    assert not lp.errors, lp.errors
    lp.close()


# --- טיוטה שנמצאה באחסון של הדפדפן: הרצועה "נמצאה טיוטה מקומית" -------------------------------------------------------
#
# מדצמבר 2026 טיוטה כזו אינה חוזרת לתיבה ואינה נשמרת לבד: היא מוצגת ברצועה בתוך הפתק, ומחכה ל"שמור טיוטה" או "ותר על
# הטיוטה" (``_restoreHeldDraft`` ב-``sticky-notes.js``). העזרים כאן קוראים את הרצועה כמו שהמשתמש רואה אותה.

DRAFT_SAVE, DRAFT_DISCARD = ".sticky-note-draft-save", ".sticky-note-draft-discard"

#: רצועת הטיוטה של פתק — מה שהמשתמש רואה ומה שמותר לו ללחוץ — או ``null`` כשאין רצועה.
DRAFT_BAR_JS = """(sel) => { const bar = document.querySelector(sel);
  if (!bar) return null;
  const text = (q) => { const el = bar.querySelector(q); return el ? el.textContent : null; };
  const off = (q) => { const el = bar.querySelector(q); return el ? el.disabled : null; };
  return { text: text('.sticky-note-draft-text'), status: text('.sticky-note-draft-status'),
           title: text('.sticky-note-draft-title'), body: text('.sticky-note-draft-body'),
           saveOff: off('.sticky-note-draft-save'), discardOff: off('.sticky-note-draft-discard') }; }"""

#: כל הטיוטות של פתק שבאחסון, **כמו שהן שמורות** — ``{מפתח: המחרוזת}``. מי שבודק שטיוטה לא השתנתה משווה את המחרוזות.
STORED_DRAFTS_JS = """(id) => { const exact = 'sticky-notes:held-draft:' + id; const out = {};
  for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i);
    if (k === exact || k.startsWith(exact + ':')) out[k] = localStorage.getItem(k); } return out; }"""

#: כותב טיוטה לפתק שבמסך, כמו שלשונית אחרת השאירה אותה. **הבסיס שלה הוא מה שהשרת מחזיק עכשיו** — הגוף, השם והאסימון
#: שהמנהל קרא — כלומר טיוטה שהשרת לא השתנה מאז שנכתבה: המצב שבו הקוד שלפני דצמבר 2026 שמר אותה בלי לשאול. האסימון
#: נלקח מהעמוד ולא נבנה בבדיקה, כדי שיהיה בדיוק המחרוזת שהשרת מחזיר.
SEED_DRAFT_JS = """([id, key, content, title, over]) => {
    const m = window.__mgr; const e = m.notes.get(id); const b = m._noteBase(e);
    const shown = (e.data && typeof e.data.title === 'string') ? e.data.title : '';
    const now = Date.now();
    const d = Object.assign({ v: 1, ts: now, at: now,
      base: { content: b.content, title: shown, updated_at: b.updated_at || null },
      local: { content, title: title === null ? shown : title }, unconfirmed: [] }, over || {});
    const k = 'sticky-notes:held-draft:' + id + (key ? ':' + key : '');
    localStorage.setItem(k, JSON.stringify(d));
    return k; }"""


def _seed_draft(lp, nid, content, *, title=None, key="another-tab", over=None, page=None):
    """טיוטה של ``nid`` באחסון של הדפדפן — ראו ``SEED_DRAFT_JS``. ``title=None`` — הטיוטה אינה משנה את השם. מחזיר את המפתח."""
    return (page or lp.page).evaluate(SEED_DRAFT_JS, [nid, key, content, title, over])


def _draft_bar(lp, nid, page=None):
    return (page or lp.page).evaluate(DRAFT_BAR_JS, lp.sel(nid, ".sticky-note-draft"))


def _wait_draft_bar(lp, nid, ready=True, page=None, timeout=8000):
    """ממתין לרצועת הטיוטה של הפתק, ומחזיר אותה. ``ready`` — עד ש"שמור טיוטה" פעיל, כלומר הטיוטה כבר נבדקה מול השרת."""
    page = page or lp.page
    page.wait_for_selector(lp.sel(nid, ".sticky-note-draft"), timeout=timeout)
    if ready:
        page.wait_for_function("(sel) => { const b = document.querySelector(sel); return !!b && !b.disabled; }",
                               arg=lp.sel(nid, DRAFT_SAVE), timeout=timeout)
    return _draft_bar(lp, nid, page)


def _wait_no_draft_bar(lp, nid, page=None, timeout=8000):
    (page or lp.page).wait_for_selector(lp.sel(nid, ".sticky-note-draft"), state="detached", timeout=timeout)


def _wait_draft_status(lp, nid, fragment, page=None, timeout=8000):
    """ממתין ששורת המצב של הרצועה תכיל את ``fragment``, ומחזיר את הרצועה."""
    page = page or lp.page
    page.wait_for_function(
        "([sel, part]) => { const s = document.querySelector(sel); return !!s && s.textContent.includes(part); }",
        arg=[lp.sel(nid, ".sticky-note-draft-status"), fragment], timeout=timeout)
    return _draft_bar(lp, nid, page)


def _sent_to(lp, nid, since=0):
    """מה שהדף שלח לשמירה עבור ``nid`` — ``{שדה: ערך}`` לכל בקשה שכללה אותו, מאז ``since`` ב-``lp.sent``."""
    return [req[nid] for req in lp.sent[since:] if nid in req]


def _sent_texts(lp, nid, since=0):
    """הגופים שהדף שלח לשמירה עבור ``nid``, לפי הסדר. בקשה בלי גוף (הזזה, גודל) אינה כאן."""
    return [fields["content"] for fields in _sent_to(lp, nid, since) if "content" in fields]


def test_entering_edit_after_an_agent_update_edits_the_new_content_and_overwrites_nothing(board):
    """התרחיש שקרה: פתק פתוח, סוכן מעדכן אותו, נכנסים לעריכה בלי רענון — והעריכה על הגרסה החדשה."""
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_function(
        """(sel) => document.querySelector(sel).value === 'גרסה חדשה מהסוכן'""", arg=board.sel(N1, ".sticky-note-content"))
    board.page.keyboard.press("End")
    board.page.keyboard.type(" + שלי")
    board.page.locator(board.sel(N1, ".sticky-note-content")).blur()
    board.wait_saved(N1, "גרסה חדשה מהסוכן + שלי")


def test_a_save_on_a_stale_screen_is_refused_and_does_not_overwrite(board):
    """שכבת הביטחון: הרענון בכניסה נכשל, המשתמש מקליד על הגרסה הישנה — 409, והשרת שומר את מה שהסוכן כתב."""
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    board.fail_note_get = 1  # הרענון בכניסה לעריכה נכשל
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.keyboard.press("End")
    board.page.keyboard.type(" + שלי")
    board.page.wait_for_selector(board.sel(N1, ".sticky-note-remote"), timeout=8000)
    board.page.wait_for_timeout(1500)
    assert board.doc(N1)["content"] == "גרסה חדשה מהסוכן", "השמירה דרסה את העדכון"
    assert board.textarea(N1) == "גרסה ישנה + שלי", "מה שהמשתמש הקליד לא נגעו בו"


def test_an_update_while_typing_does_not_replace_the_text_and_update_brings_it_with_undo(board):
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.page.keyboard.type(" — טיוטה")
    board.wait_saved(N1, "גרסה ישנה — טיוטה")
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    board.poll_now()
    board.page.wait_for_selector(board.sel(N1, ".sticky-note-remote"), timeout=8000)
    assert board.textarea(N1) == "גרסה ישנה — טיוטה", "התיבה הוחלפה מתחת לידיים"
    board.page.click(board.sel(N1, ".sticky-note-remote-update"))
    assert board.textarea(N1) == "גרסה חדשה מהסוכן"
    assert board.page.query_selector(board.sel(N1, ".sticky-note-remote")) is None


def test_ignore_keeps_my_version_and_saves_it_over_the_update(board):
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.page.keyboard.type(" — שלי")
    board.wait_saved(N1, "גרסה ישנה — שלי")
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    board.poll_now()
    board.page.wait_for_selector(board.sel(N1, ".sticky-note-remote"), timeout=8000)
    board.page.keyboard.type("!")
    before = len(board.answers)
    board.page.click(board.sel(N1, ".sticky-note-remote-ignore"))
    board.wait_saved(N1, "גרסה ישנה — שלי!")
    # הבחירה עצמה מיישרת את האסימון — השמירה עוברת בבקשה אחת, בלי 409 בדרך.
    assert not [a for a in board.answers[before:] if a[2] == 409], board.answers[before:]


def test_a_note_that_is_not_being_edited_updates_without_reload(board):
    board.agent_writes(N1, "עודכן ברקע")
    board.poll_now()
    board.page.wait_for_function("(sel) => document.querySelector(sel).value === 'עודכן ברקע'",
                                 arg=board.sel(N1, ".sticky-note-content"))


def test_a_new_note_from_an_agent_appears_and_a_deleted_one_goes(board):
    board.db.sticky_notes.docs.append(_doc(N2, "פתק חדש מהסוכן", position_x=420, updated_at=_stored_now()))
    board.poll_now()
    board.page.wait_for_selector(board.sel(N2), timeout=8000)
    board.db.sticky_notes.docs[:] = [d for d in board.db.sticky_notes.docs if d["_id"] != N1]
    board.poll_now()
    board.page.wait_for_selector(board.sel(N1), state="detached", timeout=8000)


# ---------------------------------------------------------------------------
# הסמן, הלחיצה, הביטול והיציאה מעריכה
# ---------------------------------------------------------------------------

MD_OLD = "# כותרת\nשורה ראשונה\nשורה שנייה"
MD_NEW = "# כותרת\nשורה חדשה\nשורה ראשונה\nשורה שנייה"

ROW_JS = """(args) => { const [sel, text] = args;
  const row = [...document.querySelectorAll(sel + ' .sticky-task-line')].find(r => r.textContent.trim() === text);
  if (!row) return null; const r = row.getBoundingClientRect();
  return { x: r.left + Math.min(20, r.width / 2), y: r.top + r.height / 2 }; }"""
#: האם עדכון מהשרת מחכה ללחיצה שתסתיים (``_deferWhilePressed``).
DEFERRED_JS = "(id) => !!window.__mgr.notes.get(id).deferredRemote"
CARET_JS = """(sel) => { const t = document.querySelector(sel);
  return { value: t.value, after: t.value.slice(t.selectionStart, t.selectionStart + 10),
           focused: document.activeElement === t }; }"""


@pytest.fixture
def md_board(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, MD_OLD))
    lp = LivePage(browser, client, BOARD_MANAGER)
    lp.wait_note(N1)
    yield lp
    assert not lp.errors, lp.errors
    lp.close()


def test_the_caret_lands_on_the_clicked_line_after_the_content_was_swapped(md_board):
    """הלחיצה חושבה מול התצוגה הישנה; אחרי שהתוכן מתחלף, הסמן על אותו טקסט ולא באותו היסט."""
    md_board.agent_writes(N1, MD_NEW)
    pos = md_board.page.evaluate(ROW_JS, [md_board.sel(N1), "שורה שנייה"])
    md_board.page.mouse.click(pos["x"], pos["y"])
    md_board.page.wait_for_function("(sel) => document.querySelector(sel).value.includes('שורה חדשה')",
                                    arg=md_board.sel(N1, ".sticky-note-content"))
    caret = md_board.page.evaluate(CARET_JS, md_board.sel(N1, ".sticky-note-content"))
    assert caret["focused"] and caret["after"].startswith("שורה שנייה"), caret


def test_an_update_during_a_press_waits_for_the_press_to_end(md_board):
    """עדכון שמגיע כשהאצבע על התצוגה אינו בונה אותה מחדש מתחת לאצבע."""
    md_board.agent_writes(N1, MD_NEW)
    pos = md_board.page.evaluate(ROW_JS, [md_board.sel(N1), "שורה שנייה"])
    md_board.page.mouse.move(pos["x"], pos["y"])
    md_board.page.mouse.down()
    md_board.poll_now()
    assert md_board.page.evaluate(DEFERRED_JS, N1), "תשובת הפתק לא הגיעה בזמן הלחיצה — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    view = md_board.page.eval_on_selector(md_board.sel(N1, ".sticky-note-tasks"), "e => e.textContent")
    assert "שורה חדשה" not in view, "התצוגה נבנתה מחדש באמצע לחיצה"
    md_board.page.mouse.up()
    md_board.page.wait_for_function("(sel) => document.querySelector(sel).value.includes('שורה חדשה')",
                                    arg=md_board.sel(N1, ".sticky-note-content"))
    caret = md_board.page.evaluate(CARET_JS, md_board.sel(N1, ".sticky-note-content"))
    assert caret["after"].startswith("שורה שנייה"), caret
    md_board.page.wait_for_timeout(500)
    assert md_board.page.query_selector(md_board.sel(N1, ".sticky-note-remote")) is None, "התראה על עדכון שכבר הוחל"


def test_undo_after_an_applied_update_does_not_bring_back_the_old_version(board):
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.page.keyboard.type(" — שלי")
    board.wait_saved(N1, "גרסה ישנה — שלי")
    board.page.locator(board.sel(N1, ".sticky-note-content")).blur()
    board.page.wait_for_timeout(800)  # ההתפרצות נסגרת ונדחפת למחסנית
    assert board.page.eval_on_selector(board.sel(N1, ".sticky-note-undo"), "b => b.disabled") is False
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    board.poll_now()
    board.page.wait_for_function("(sel) => document.querySelector(sel).value === 'גרסה חדשה מהסוכן'",
                                 arg=board.sel(N1, ".sticky-note-content"))
    assert board.page.eval_on_selector(board.sel(N1, ".sticky-note-undo"), "b => b.disabled") is True
    board.page.click(board.sel(N1, ".sticky-note-undo"), force=True)
    board.page.wait_for_timeout(1200)
    assert board.doc(N1)["content"] == "גרסה חדשה מהסוכן"


def test_leaving_edit_without_changes_loads_the_waiting_update(board):
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    board.poll_now()
    board.page.wait_for_selector(board.sel(N1, ".sticky-note-remote"), timeout=8000)
    assert board.textarea(N1) == "גרסה ישנה", "פתק בעריכה הוחלף מתחת לידיים"
    board.page.mouse.click(1000, 700)  # מחוץ לפתק
    board.page.wait_for_function("(sel) => document.querySelector(sel).value === 'גרסה חדשה מהסוכן'",
                                 arg=board.sel(N1, ".sticky-note-content"))
    assert board.page.query_selector(board.sel(N1, ".sticky-note-remote")) is None


def _try_to_close(lp):
    """ניסיון סגירה אמיתי (``page.close(run_before_unload=True)``, Playwright 1.49) — מחזיר את סוגי הדיאלוגים
    שהדפדפן הציג. דיאלוג ``beforeunload`` נדחה (``dismiss`` = "להישאר בעמוד"), והעמוד נשאר פתוח."""
    shown = []

    def on_dialog(dialog):
        shown.append(dialog.type)
        dialog.dismiss()

    lp.page.on("dialog", on_dialog)
    lp.page.close(run_before_unload=True)
    # ``close`` עם ``run_before_unload`` אינו ממתין לסגירה. ממתינים לאירוע ``close`` — ובזמן ההמתנה Playwright
    # מעביר את אירוע הדיאלוג; דיאלוג שנדחה משאיר את העמוד פתוח, וההמתנה נגמרת בתום הזמן.
    try:
        lp.page.wait_for_event("close", timeout=2000)
    except PlaywrightTimeout:
        pass
    return shown


def test_closing_the_tab_with_nothing_held_does_not_ask(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, "גוף"))
    lp = LivePage(browser, client, BOARD_MANAGER)
    lp.wait_note(N1)
    lp.page.click(lp.sel(N1, ".sticky-note-content"))  # אינטראקציה — בלעדיה הדפדפן לא היה שואל ממילא
    lp.page.keyboard.press("End")
    assert _try_to_close(lp) == []
    assert lp.page.is_closed(), "אין מה לאבד — העמוד נסגר בלי שאלה"
    lp.close()


def test_closing_the_tab_with_a_held_change_asks_first(board):
    """הדפדפן **מציג** את השאלה — לא רק שהאירוע בוטל. השינוי המוחזק אינו נשלח בסגירה, ובלי השאלה היה נעלם."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.page.keyboard.type(" — שלי")
    board.wait_saved(N1, "גרסה ישנה — שלי")
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    board.poll_now()
    board.page.wait_for_selector(board.sel(N1, ".sticky-note-remote"), timeout=8000)
    board.page.keyboard.type("!")
    assert _try_to_close(board) == ["beforeunload"]
    assert not board.page.is_closed(), "בחירה להישאר משאירה את העמוד"
    assert board.textarea(N1) == "גרסה ישנה — שלי!"
    assert board.doc(N1)["content"] == "גרסה חדשה מהסוכן", "השינוי המוחזק לא נשלח בסגירה"


# ---------------------------------------------------------------------------
# המשטחים
# ---------------------------------------------------------------------------

FILE_ID = "f" * 24


def test_a_note_on_a_markdown_file_updates_live(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, "על הקובץ", board_id=None, file_id=FILE_ID, mode=""))
    lp = LivePage(browser, client, f"window.__mgr = new window.StickyNotesManager('{FILE_ID}');",
                  host_html='<div id="md-content"><p data-source-line="0">שורה</p></div>')
    lp.wait_note(N1)
    lp.agent_writes(N1, "על הקובץ — עודכן")
    lp.poll_now()
    lp.page.wait_for_function("(sel) => document.querySelector(sel).value === 'על הקובץ — עודכן'",
                              arg=lp.sel(N1, ".sticky-note-content"))
    assert ("GET", f"/api/sticky-notes/{FILE_ID}?versions=1") in lp.requests
    assert not lp.errors, lp.errors
    lp.close()


def test_a_note_in_the_repo_browser_updates_live(browser, client, monkeypatch):
    monkeypatch.setattr(client.api, "repo_file_exists", lambda *a, **k: True)
    client.db.sticky_notes.docs.append(_doc(N1, "בריפו", board_id=None, repo_name="CodeBot", repo_path="docs/a.md"))
    lp = LivePage(browser, client,
                  "window.__mgr = new window.StickyNotesManager({ repo: 'CodeBot', path: 'docs/a.md', "
                  "container: document.getElementById('host') });",
                  host_html='<div id="host" style="position:relative;height:700px;overflow:hidden"></div>')
    lp.wait_note(N1)
    lp.agent_writes(N1, "בריפו — עודכן")
    lp.poll_now()
    lp.page.wait_for_function("(sel) => document.querySelector(sel).value === 'בריפו — עודכן'",
                              arg=lp.sel(N1, ".sticky-note-content"))
    assert not lp.errors, lp.errors
    lp.close()


OVERLAY_HOST = '<div id="overlay" style="position:fixed;inset:0"></div>'
OPEN_JS = """async (url) => { const r = await fetch(url); const d = await r.json();
  window.__mgr.openOverlayNote(d.note); return true; }"""


@pytest.mark.parametrize("surface", ["archive", "filesPage"])
def test_the_note_open_over_a_page_updates_live_and_closes_when_it_is_gone(browser, client, surface):
    if surface == "archive":
        client.db.sticky_notes.docs.append(_doc(N1, "בארכיון", board_id=None, title="שם", archived_at=T0))
        open_url = f"/api/sticky-notes/archive/{N1}"
    else:
        client.db.sticky_notes.docs.append(_doc(N1, "נעוץ", files_page_pinned_at=T0))
        open_url = f"/api/sticky-notes/files-page/{N1}"
    manager = ("window.__gone = []; window.__mgr = new window.StickyNotesManager({ %s: true, "
               "container: document.getElementById('overlay'), anchorHost: null, "
               "onOverlayNoteGone: (id) => window.__gone.push(id) });" % surface)
    lp = LivePage(browser, client, manager, host_html=OVERLAY_HOST)
    lp.page.evaluate(OPEN_JS, open_url)
    lp.wait_note(N1)
    lp.agent_writes(N1, "עודכן ממקום אחר")
    lp.poll_now()
    lp.page.wait_for_function("(sel) => document.querySelector(sel).value === 'עודכן ממקום אחר'",
                              arg=lp.sel(N1, ".sticky-note-content"))
    lp.db.sticky_notes.docs[:] = []
    lp.poll_now()
    lp.page.wait_for_selector(lp.sel(N1), state="detached", timeout=8000)
    assert lp.page.evaluate("window.__gone") == [N1]
    assert not lp.errors, lp.errors
    lp.close()


# ---------------------------------------------------------------------------
# הקצב, 401, וההתראה בעין
# ---------------------------------------------------------------------------

def _versions_calls(lp):
    return sum(1 for m, p in lp.requests if m == "GET" and p.endswith("?versions=1"))


def test_the_poll_runs_every_fifteen_seconds_only_while_the_tab_is_visible(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, "גוף"))
    # השעון המדומה מותקן לפני הטעינה: טיימר שנדרך בשעון האמיתי אינו נורה ב-``run_for``.
    lp = LivePage(browser, client, BOARD_MANAGER, before_goto=lambda page: page.clock.install())
    lp.page.wait_for_timeout(300)
    start = _versions_calls(lp)
    assert start == 1, "הדגימה הראשונה רצה מיד אחרי הטעינה"
    lp.page.clock.run_for(14_000)
    lp.page.wait_for_timeout(200)
    assert _versions_calls(lp) == start, "דגמה לפני 15 שניות"
    lp.page.clock.run_for(1_500)
    lp.page.wait_for_timeout(200)
    assert _versions_calls(lp) == start + 1
    lp.page.evaluate("Object.defineProperty(document, 'visibilityState', { get: () => 'hidden', configurable: true })")
    lp.page.clock.run_for(5 * 60_000)
    lp.page.wait_for_timeout(200)
    assert _versions_calls(lp) == start + 1, "לשונית מוסתרת דגמה"
    lp.page.evaluate("""() => {
        Object.defineProperty(document, 'visibilityState', { get: () => 'visible', configurable: true });
        document.dispatchEvent(new Event('visibilitychange')); }""")
    lp.page.wait_for_timeout(300)
    assert _versions_calls(lp) == start + 2, "החזרה ללשונית לא שאלה מיד"
    lp.page.evaluate("window.dispatchEvent(new Event('focus'))")
    lp.page.wait_for_timeout(200)
    assert _versions_calls(lp) == start + 2, "חזרה לחלון בתוך הרצפה שאלה שוב"
    lp.page.clock.run_for(5_500)
    lp.page.evaluate("window.dispatchEvent(new Event('focus'))")
    lp.page.wait_for_timeout(300)
    assert _versions_calls(lp) == start + 3, "חזרה לחלון אחרי הרצפה לא שאלה"
    assert not lp.errors, lp.errors
    lp.close()


def test_a_401_stops_the_poll(board, monkeypatch):
    with board.client.session_transaction() as sess:
        sess.clear()
    board.poll_now()
    board.page.wait_for_function("() => window.__mgr._livePoll.stopped === true", timeout=5000)
    assert any("session ended (401)" in text for kind, text in board.console if kind == "warning")


def _show_notice(lp):
    lp.page.click(lp.sel(N1, ".sticky-note-content"))
    lp.page.wait_for_timeout(300)
    lp.page.keyboard.press("End")
    lp.page.keyboard.type(" שלי")
    lp.wait_saved(N1, lp.doc(N1)["content"].split(" שלי")[0] + " שלי")
    lp.agent_writes(N1, "עדכון")
    lp.poll_now()
    lp.page.wait_for_selector(lp.sel(N1, ".sticky-note-remote"), timeout=8000)


from test_sticky_note_search_browser import PAPERS, _contrast, _darkest, _mode, _pixels  # noqa: E402


@pytest.mark.parametrize("paper", PAPERS)
@pytest.mark.parametrize("theme", [None, "high-contrast"])
def test_the_notice_is_readable_and_fits_on_every_paper(browser, client, paper, theme):
    client.db.sticky_notes.docs.append(_doc(N1, "גוף", color=paper, width=260, height=220))
    lp = LivePage(browser, client, BOARD_MANAGER.replace("window.__mgr", (
        f"document.documentElement.setAttribute('data-theme', '{theme}'); window.__mgr") if theme else "window.__mgr"),
        viewport=(700, 600), context_opts={"device_scale_factor": 2})
    lp.wait_note(N1)
    _show_notice(lp)
    box_js = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"
    note = lp.page.eval_on_selector(lp.sel(N1), box_js)
    bar = lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-remote"), box_js)
    text = lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-remote-text"), box_js)
    btns = lp.page.eval_on_selector_all(lp.sel(N1, ".sticky-note-remote-btn"), f"bs => bs.map({box_js})")
    im = _pixels(lp.page)
    bg = _mode(im, (bar[0] + 2, bar[1] + 1, bar[0] + 5, bar[1] + 3), 2)
    # טקסט כהה על רקע בהיר — הפיקסל הכהה ביותר; בניגודיות הגבוהה (לבן על שחור) — הבהיר ביותר.
    span = [(x, y) for y in range(int(text[1] * 2), int(text[3] * 2)) for x in range(int(text[0] * 2), int(text[2] * 2))]
    ink = _darkest(im, text, 2) if sum(bg) > 380 else max((im.getpixel(pt) for pt in span), key=sum)
    lp.close()
    # הרצועה והכפתורים בתוך הפתק — שום דבר לא גולש מהרוחב שלו.
    for box in [bar] + btns:
        assert note[0] - 0.5 <= box[0] and box[2] <= note[2] + 0.5, (box, note)
    assert _contrast(ink, bg) >= 7, (paper, theme, ink, bg)


# ---------------------------------------------------------------------------
# ירידה מהמסך, והטעינה הראשונה מהקאש
# ---------------------------------------------------------------------------

def test_a_poll_that_knows_none_of_the_notes_removes_nothing(board, monkeypatch):
    """דגימה ריקה או של מקום אחר אינה ראיה שהפתקים עזבו (``one-way-sync-orphans``)."""
    import sticky_notes_target as snt

    monkeypatch.setattr(snt, "board_notes_filter", lambda user_id, board_id: {"user_id": user_id, "board_id": "אין-כזה"})
    before = len(board.requests)
    board.poll_now()
    assert board.page.query_selector(board.sel(N1)) is not None
    assert not [r for r in board.requests[before:] if r[1].startswith("/api/sticky-notes/note/")], "נבדק פתק על סמך דגימה ריקה"
    assert any("knows none" in text for kind, text in board.console if kind == "warning")


def test_a_note_deleted_elsewhere_while_being_edited_stays_on_screen(board):
    # פתק שני בלוח — אחרת הדגימה אחרי המחיקה ריקה, ובדיקת החפיפה לבדה הייתה משאירה את הפתק.
    board.db.sticky_notes.docs.append(_doc(N2, "פתק שני", position_x=420, updated_at=_stored_now()))
    board.poll_now()
    board.page.wait_for_selector(board.sel(N2), timeout=8000)
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(300)
    board.page.keyboard.press("End")
    board.page.keyboard.type(" — שלי")
    board.page.wait_for_timeout(1200)
    board.db.sticky_notes.docs[:] = [d for d in board.db.sticky_notes.docs if d["_id"] != N1]
    board.poll_now()
    board.page.wait_for_timeout(500)
    assert board.page.query_selector(board.sel(N1)) is not None, "פתק בעריכה ירד מתחת לידיים"
    assert board.textarea(N1) == "גרסה ישנה — שלי"


def test_a_note_opened_for_editing_from_the_cache_is_not_rebuilt_when_the_list_arrives(browser, client):
    """הפתקים מוצגים קודם מהקאש; מי שנכנס לעריכה לפני שהרשימה הגיעה אינו מאבד אותה."""
    # הסוכן כתב אחרי שהקאש נשמר — ולכן לשרת אסימון חדש יותר (כל שינוי תוכן מזיז אותו).
    client.db.sticky_notes.docs.append(_doc(N1, "בשרת", updated_at=_stored_now()))
    cached = {"ts": 4102444800000, "notes": [{
        "id": N1, "board_id": BOARD, "content": "מהקאש", "title": "", "color": "#ffffcc", "mode": "surface",
        "position": {"x": 40, "y": 40}, "size": {"width": 360, "height": 260}, "updated_at": T0.isoformat()}]}
    seed = ("localStorage.setItem('sticky-notes:board:%s', %s);" % (BOARD, json.dumps(json.dumps(cached, ensure_ascii=False))))

    def hold(page):
        page.add_init_script(seed)

    lp = LivePage(browser, client, BOARD_MANAGER, before_goto=hold, hold_list=True)
    # הרענון בכניסה לעריכה נכשל — כך ההקלדה נשארת על הגרסה מהקאש, והטעינה פוגשת פתק שנגעו בו.
    lp.fail_note_get = 1
    lp.page.wait_for_selector(lp.sel(N1), timeout=8000)
    assert lp.held, "הרשימה המלאה לא נעצרה — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    lp.page.click(lp.sel(N1, ".sticky-note-content"))
    lp.page.keyboard.press("End")
    lp.page.keyboard.type(" + שלי")
    lp.page.wait_for_timeout(1500)
    lp.release_list()
    lp.page.wait_for_timeout(800)
    state = lp.page.evaluate("""(sel) => { const t = document.querySelector(sel);
        return { value: t.value, focused: document.activeElement === t,
                 count: document.querySelectorAll('.sticky-note').length }; }""",
                             lp.sel(N1, ".sticky-note-content"))
    assert state["count"] == 1 and state["focused"], state
    assert state["value"] == "מהקאש + שלי", "הטקסט שהוקלד הוחלף"
    assert lp.page.query_selector(lp.sel(N1, ".sticky-note-remote")) is not None, "השרת מחזיק גרסה אחרת — צריך התראה"
    assert lp.doc(N1)["content"] == "בשרת", "הקלדה על הקאש נשמרה מעל השרת"
    assert not lp.errors, lp.errors
    lp.close()


def test_a_cached_note_deleted_on_the_server_stays_while_it_is_being_edited(browser, client):
    """הרשימה מהשרת אינה מכירה את הפתק — אבל המשתמש כבר עורך אותו מהקאש, והוא אינו נעלם מתחת לידיים."""
    client.db.sticky_notes.docs.append(_doc(N1, "נשאר בשרת"))
    cached = {"ts": 4102444800000, "notes": [
        {"id": nid, "board_id": BOARD, "content": text, "title": "", "color": "#ffffcc", "mode": "surface",
         "position": {"x": x, "y": 40}, "size": {"width": 300, "height": 220}, "updated_at": T0.isoformat()}
        for nid, text, x in ((N1, "נשאר בשרת", 40), (N2, "נמחק בשרת", 380))]}
    seed = ("localStorage.setItem('sticky-notes:board:%s', %s);" % (BOARD, json.dumps(json.dumps(cached, ensure_ascii=False))))
    lp = LivePage(browser, client, BOARD_MANAGER, before_goto=lambda page: page.add_init_script(seed), hold_list=True)
    lp.fail_note_get = 1
    lp.page.wait_for_selector(lp.sel(N2), timeout=8000)
    assert lp.held, "הרשימה המלאה לא נעצרה"
    lp.page.click(lp.sel(N2, ".sticky-note-content"))
    lp.page.keyboard.press("End")
    lp.page.keyboard.type(" + שלי")
    lp.release_list()
    lp.page.wait_for_timeout(800)
    assert lp.page.query_selector(lp.sel(N2)) is not None, "פתק בעריכה ירד בטעינה"
    assert lp.textarea(N2) == "נמחק בשרת + שלי"
    assert not lp.errors, lp.errors
    lp.close()


def test_a_destroyed_manager_stops_polling(board):
    """החלפת קובץ בדפדפן הריפו מפרקת את המנהל — הדגימה שלו נעצרת איתו, ואינה ממשיכה לשאול על משטח שאינו."""
    board.page.evaluate("window.__mgr.destroy()")
    before = _versions_calls(board)
    board.page.evaluate("""() => { window.dispatchEvent(new Event('focus'));
                                   document.dispatchEvent(new Event('visibilitychange')); }""")
    board.page.wait_for_timeout(5600)
    board.page.evaluate("window.dispatchEvent(new Event('focus'))")
    board.page.wait_for_timeout(300)
    assert _versions_calls(board) == before



def test_a_save_whose_answer_was_lost_is_recognized_as_ours_and_not_shown_as_an_update(board):
    """השרת כתב, החיבור נקטע לפני התשובה: הניסיון החוזר מקבל 409 על הכתיבה **שלנו** — ולא מוצגת התראה."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(300)
    board.drop_save_responses = 1
    board.page.keyboard.press("End")
    board.page.keyboard.type(" — שלי")
    board.page.wait_for_timeout(400)
    board.page.keyboard.type("!")
    board.wait_saved(N1, "גרסה ישנה — שלי!")
    assert [a for a in board.answers if a[2] == 409], "הניסיון החוזר לא עבר במסלול ה-409 — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    assert board.page.query_selector(board.sel(N1, ".sticky-note-remote")) is None, "התראה על הטקסט של המשתמש עצמו"
    assert board.textarea(N1) == "גרסה ישנה — שלי!"


def test_an_update_during_a_touch_press_waits_for_the_finger_to_lift(browser, client):
    """במגע הלחיצה יכולה להגיע במשימה נפרדת אחרי ``pointerup`` — העדכון ממתין גם לה."""
    from _browser_harness import Touch

    client.db.sticky_notes.docs.append(_doc(N1, MD_OLD))
    lp = LivePage(browser, client, BOARD_MANAGER, context_opts={"has_touch": True, "is_mobile": True})
    lp.wait_note(N1)
    lp.agent_writes(N1, MD_NEW)
    pos = lp.page.evaluate(ROW_JS, [lp.sel(N1), "שורה שנייה"])
    touch = Touch(lp.page.context.new_cdp_session(lp.page))
    touch.start(pos["x"], pos["y"])
    lp.poll_now()
    assert lp.page.evaluate(DEFERRED_JS, N1), "תשובת הפתק לא הגיעה בזמן המגע — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    view = lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-tasks"), "e => e.textContent")
    assert "שורה חדשה" not in view, "התצוגה נבנתה מחדש מתחת לאצבע"
    touch.end()
    lp.page.wait_for_function("(sel) => document.querySelector(sel).value.includes('שורה חדשה')",
                              arg=lp.sel(N1, ".sticky-note-content"))
    caret = lp.page.evaluate(CARET_JS, lp.sel(N1, ".sticky-note-content"))
    assert caret["after"].startswith("שורה שנייה"), caret
    assert not lp.errors, lp.errors
    lp.close()


# ---------------------------------------------------------------------------
# סבב הריוויו: שמירה אחת בכל רגע, פתק שאינו יורד עם החלטה פתוחה, וסדר הקריאות
# ---------------------------------------------------------------------------

def _saves(lp, since=0):
    """בקשות השמירה (``PUT`` של פתק, ``POST`` מרוכז) מאז ``since`` ברשימת הבקשות."""
    return [r for r in lp.requests[since:] if (r[0] == "PUT" and r[1].startswith("/api/sticky-notes/note/")
                                               and r[1].count("/") == 4) or (r[0] == "POST" and r[1].endswith("/batch"))]


def _wait_until(lp, predicate, timeout_s=8.0, what="התנאי"):
    import time
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return
        lp.page.wait_for_timeout(100)
    raise AssertionError(f"{what} לא התקיים")


def test_a_save_waits_for_the_one_in_flight_so_an_old_save_never_overwrites_a_newer_one(board):
    """שתי שמירות של אותו פתק באוויר יחד, והשרת מעבד את החדשה קודם: הישנה מקבלת 409, והפיוס — שרואה את
    החדשה כבסיס — היה שולח את הישנה שוב מעליה. שמירה אחת בכל רגע לכל פתק סוגרת את זה מהשורש."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.hold_saves = True
    board.page.keyboard.type(" א")
    _wait_until(board, lambda: len(board.held_saves) >= 1, what="השמירה הראשונה יצאה")
    board.page.keyboard.type(" ב")
    # יציאה מעריכה שולחת מיד (``_flushFor``) — גם היא ממתינה לשמירה שבאוויר, ולא שולחת לצידה.
    board.page.locator(board.sel(N1, ".sticky-note-content")).blur()
    board.page.wait_for_timeout(4500)  # ה-debounce, וגם סבב של השמירה הכפויה ברקע (3.5 שניות)
    in_flight = len(board.held_saves)
    # השרת מעבד את מה שבאוויר מהחדש לישן — הסדר שבו הישן היה נכתב אחרון.
    board.release_saves(order=list(reversed(range(in_flight))), pause_ms=1500)
    board.wait_saved(N1, "גרסה ישנה א ב")
    board.page.wait_for_timeout(1500)
    assert board.doc(N1)["content"] == "גרסה ישנה א ב", "שמירה ישנה נכתבה מעל חדשה"
    assert in_flight == 1, f"{in_flight} שמירות של אותו פתק היו באוויר יחד"


def test_hiding_the_tab_with_an_unsaved_edit_sends_it_once_and_shows_no_notice(board):
    """עד נובמבר 2026 ההסתרה שלחה את אותו מטען פעמיים (``keepalive`` ומסלול מרוכז) עם אותו אסימון; אחד קיבל
    409, והפיוס הציג "יש עדכון חדש" על הטקסט של המשתמש עצמו."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    since = len(board.requests)
    board.page.keyboard.type(" — שלי")
    board.page.evaluate("""() => {
        Object.defineProperty(document, 'visibilityState', { get: () => 'hidden', configurable: true });
        document.dispatchEvent(new Event('visibilitychange')); }""")
    board.wait_saved(N1, "גרסה ישנה — שלי")
    board.page.wait_for_timeout(1500)
    board.page.evaluate("""() => {
        Object.defineProperty(document, 'visibilityState', { get: () => 'visible', configurable: true });
        document.dispatchEvent(new Event('visibilitychange')); }""")
    board.page.wait_for_timeout(1200)
    assert len(_saves(board, since)) == 1, _saves(board, since)
    assert not [a for a in board.answers if a[2] == 409], board.answers
    assert board.page.query_selector(board.sel(N1, ".sticky-note-remote")) is None, "התראה על הטקסט של המשתמש עצמו"


TOASTS = "window.__toasts = []; window.ckToast = (message) => { window.__toasts.push(String(message)); return true; };"


def _overlay_page(browser, client, surface):
    manager = (TOASTS + " window.__closed = []; window.__mgr = new window.StickyNotesManager({ %s: true, "
               "container: document.getElementById('overlay'), anchorHost: null, "
               "onOverlayNoteClosed: (s) => window.__closed.push(s.id) });" % surface)
    lp = LivePage(browser, client, manager, host_html=OVERLAY_HOST)
    url = f"/api/sticky-notes/archive/{N1}" if surface == "archive" else f"/api/sticky-notes/files-page/{N1}"
    lp.page.evaluate(OPEN_JS, url)
    lp.wait_note(N1)
    return lp


def test_closing_an_open_note_with_a_waiting_decision_keeps_it_open_and_overwrites_nothing(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, "בארכיון", board_id=None, title="שם", archived_at=T0))
    lp = _overlay_page(browser, client, "archive")
    _show_notice(lp)
    lp.page.keyboard.type("!")
    lp.page.evaluate("() => window.__mgr.closeOverlayNote()")
    assert lp.page.query_selector(lp.sel(N1)) is not None, "הפתק נסגר עם החלטה פתוחה"
    assert lp.page.evaluate("window.__closed") == []
    assert any("מחכה להחלטה" in t for t in lp.page.evaluate("window.__toasts")), lp.page.evaluate("window.__toasts")
    lp.page.wait_for_timeout(4500)  # סבב של השמירה הכפויה ברקע — מטען שנשאר בתור היה יוצא בו
    assert lp.doc(N1)["content"] == "עדכון", "השינוי המוחזק נשלח מעל העדכון"
    # ואחרי ההחלטה — הסגירה עוברת.
    lp.page.click(lp.sel(N1, ".sticky-note-remote-update"))
    lp.page.evaluate("() => window.__mgr.closeOverlayNote()")
    lp.page.wait_for_selector(lp.sel(N1), state="detached", timeout=8000)
    assert lp.page.evaluate("window.__closed") == [N1]
    assert not lp.errors, lp.errors
    lp.close()


def test_closing_an_open_note_whose_save_failed_keeps_it_open_until_it_is_saved(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, "נעוץ", files_page_pinned_at=T0))
    lp = _overlay_page(browser, client, "filesPage")
    lp.page.click(lp.sel(N1, ".sticky-note-content"))
    lp.page.wait_for_timeout(300)
    lp.page.keyboard.press("End")
    lp.fail_saves = 50
    lp.page.keyboard.type(" — שלי")
    lp.page.evaluate("() => window.__mgr.closeOverlayNote()")
    assert lp.page.query_selector(lp.sel(N1)) is not None, "הפתק נסגר עם שינוי שהשרת לא קיבל"
    assert any("עוד לא נשמרו" in t for t in lp.page.evaluate("window.__toasts")), lp.page.evaluate("window.__toasts")
    lp.fail_saves = 0
    lp.page.evaluate("() => window.__mgr.closeOverlayNote()")
    lp.page.wait_for_selector(lp.sel(N1), state="detached", timeout=8000)
    assert lp.doc(N1)["content"] == "נעוץ — שלי"
    lp.close()


def test_archiving_a_note_with_a_waiting_decision_is_refused(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, "גוף", title="שם"))
    lp = LivePage(browser, client, TOASTS + BOARD_MANAGER)
    lp.wait_note(N1)
    _show_notice(lp)
    lp.page.keyboard.type("!")
    since = len(lp.requests)
    lp.page.evaluate("(sel) => window.__mgr._archiveNote(document.querySelector(sel))", lp.sel(N1))
    assert not [r for r in lp.requests[since:] if r[1].endswith("/archive")], "פתק עם החלטה פתוחה נשלח לארכיון"
    assert lp.page.query_selector(lp.sel(N1)) is not None
    assert any("מחכה להחלטה" in t for t in lp.page.evaluate("window.__toasts"))
    assert not lp.errors, lp.errors
    lp.close()


def test_switching_away_with_a_waiting_decision_keeps_the_draft_and_offers_it_again(board):
    """הכרעת המשתמש: מעבר קובץ בדפדפן הריפו מפרק את המנהל, ואי אפשר לעצור אותו. מה שהוקלד נשמר בדפדפן, וכשהפתק מוצג
    שוב הוא מוצע ברצועה — בלי להיכנס לתיבה ובלי להישמר — וההחלטה עדיין בידי המשתמש."""
    _show_notice(board)
    board.page.keyboard.type("!")
    local = board.textarea(N1)
    # בלי הקאש של הלוח — כך הטיוטה פוגשת ישר את הפתק מהשרת (``_restoreHeldDraft`` מתוך ``loadNotes``).
    board.page.evaluate("async () => { await window.__mgr.destroy(); localStorage.removeItem('sticky-notes:board:%s'); %s }"
                        % (BOARD, BOARD_MANAGER))
    since, sent = len(board.answers), len(board.sent)
    board.wait_note(N1)
    bar = _wait_draft_bar(board, N1)
    assert bar["body"] == local, "הטקסט שהוקלד אינו מוצע ברצועה"
    assert "השתנה בשרת" in bar["status"], bar
    assert board.textarea(N1) == "עדכון", "התיבה אינה מציגה את מה שהשרת מחזיק"
    board.page.wait_for_timeout(1500)
    assert board.doc(N1)["content"] == "עדכון", "הטיוטה נשמרה מעל העדכון בלי החלטה"
    assert not board.sent[sent:], board.sent[sent:]
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, local)
    assert _sent_texts(board, N1, sent) == [local]
    # ההחלטה נעשתה מול הגרסה שמוצגת, עם האסימון שלה — ולכן השרת אינו דוחה אותה.
    assert not [a for a in board.answers[since:] if a[2] == 409], board.answers[since:]


def test_an_update_that_waited_for_a_press_does_not_override_the_newer_version_the_edit_brought(md_board):
    """הדגימה הביאה גרסה 1 בזמן הלחיצה, והיא חיכתה; הלחיצה נכנסה לעריכה, והרענון של הכניסה הביא גרסה 2. הגרסה
    שחיכתה ישנה ממה שבמסך — ואסור לה להחזיר את המסך אחורה, או להעלות עליה התראה."""
    newer = MD_NEW + "\nשורה אחרונה"
    md_board.agent_writes(N1, MD_NEW)
    pos = md_board.page.evaluate(ROW_JS, [md_board.sel(N1), "שורה שנייה"])
    md_board.page.mouse.move(pos["x"], pos["y"])
    md_board.page.mouse.down()
    md_board.poll_now()
    assert md_board.page.evaluate(DEFERRED_JS, N1), "העדכון לא חיכה ללחיצה — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    md_board.agent_writes(N1, newer)
    md_board.page.mouse.up()
    md_board.page.wait_for_function("(sel) => document.querySelector(sel).value.includes('שורה אחרונה')",
                                    arg=md_board.sel(N1, ".sticky-note-content"))
    md_board.page.wait_for_timeout(800)  # מעבר ל-``PRESS_SETTLE_MS``, כשהעדכון שחיכה היה רץ
    assert md_board.textarea(N1) == newer
    assert md_board.page.query_selector(md_board.sel(N1, ".sticky-note-remote")) is None, "התראה על גרסה ישנה"


def test_a_task_toggle_moves_the_token_so_the_next_save_is_not_refused(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, "- [ ] משימה\nטקסט"))
    lp = LivePage(browser, client, BOARD_MANAGER)
    lp.wait_note(N1)
    lp.page.click(lp.sel(N1, 'input[type="checkbox"][data-task-index="0"]'))
    _wait_until(lp, lambda: lp.doc(N1)["content"].startswith("- [x]"), what="הסימון נשמר")
    lp.page.wait_for_timeout(400)
    since = len(lp.answers)
    # הרענון בכניסה לעריכה נכשל — כך האסימון שבשמירה הוא זה שהסימון השאיר, ולא מה שהרענון היה מביא.
    lp.fail_note_get = 1
    row = lp.page.evaluate(ROW_JS, [lp.sel(N1), "טקסט"])
    lp.page.mouse.click(row["x"], row["y"])
    lp.page.wait_for_timeout(300)
    lp.page.keyboard.press("Control+End")
    lp.page.keyboard.type(" עוד")
    lp.page.locator(lp.sel(N1, ".sticky-note-content")).blur()
    lp.wait_saved(N1, "- [x] משימה\nטקסט עוד")
    assert not [a for a in lp.answers[since:] if a[2] == 409], lp.answers[since:]
    assert not lp.errors, lp.errors
    lp.close()


def test_the_poll_of_an_open_note_honors_retry_after(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, "בארכיון", board_id=None, title="שם", archived_at=T0))
    lp = _overlay_page(browser, client, "archive")
    lp.rate_limit_note_get = (1, 600)
    lp.poll_now()
    wait = lp.page.evaluate("() => window.__mgr._livePoll.backoffUntil - Date.now()")
    assert wait > 500_000, f"429 עם Retry-After של 10 דקות נענה בהמתנה של {wait} ms"
    lp.close()


def test_a_stop_while_a_poll_is_in_flight_is_not_undone_by_its_answer(board):
    """``stop()`` מבחוץ בזמן שסבב באוויר: התשובה שלו — גם הצלחה — אינה מחייה את השרשרת. כאן ה-``run`` אינו
    בודק ``isCurrent``, כמו צרכן שישכח: השרשרת אוכפת את זה בעצמה."""
    result = board.page.evaluate("""async () => {
        let calls = 0, release = null;
        const chain = window.VisiblePoll.create({ name: 'stop-test', minMs: 50, maxMs: 200,
          run: async () => { calls += 1; await new Promise((r) => { release = r; }); return 50; } });
        chain.start();
        chain.stop();
        release();
        await new Promise((r) => setTimeout(r, 500));
        const out = { calls, stopped: chain.stopped };
        chain.destroy();
        return out;
    }""")
    assert result == {"calls": 1, "stopped": True}, result


def test_closing_an_open_note_while_its_save_is_in_flight_waits_for_it_and_closes(browser, client):
    """הסגירה ממתינה לשמירה שבאוויר (שמירה אחת בכל רגע לכל פתק) — ולא מסרבת רק כי היא עוד לא חזרה."""
    client.db.sticky_notes.docs.append(_doc(N1, "נעוץ", files_page_pinned_at=T0))
    lp = _overlay_page(browser, client, "filesPage")
    lp.page.click(lp.sel(N1, ".sticky-note-content"))
    lp.page.wait_for_timeout(300)
    lp.page.keyboard.press("End")
    lp.hold_saves = True
    lp.page.keyboard.type(" — שלי")
    _wait_until(lp, lambda: len(lp.held_saves) >= 1, what="השמירה יצאה")
    lp.page.evaluate("() => { window.__closing = window.__mgr.closeOverlayNote(); }")
    lp.page.wait_for_timeout(300)
    lp.release_saves()
    lp.page.wait_for_selector(lp.sel(N1), state="detached", timeout=8000)
    assert lp.page.evaluate("window.__toasts") == []
    assert lp.doc(N1)["content"] == "נעוץ — שלי"
    lp.close()


def test_unpinning_from_the_files_page_with_a_waiting_decision_is_refused(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, "נעוץ", files_page_pinned_at=T0))
    lp = _overlay_page(browser, client, "filesPage")
    _show_notice(lp)
    lp.page.keyboard.type("!")
    since = len(lp.requests)
    lp.page.evaluate("(sel) => window.__mgr._toggleFilesPagePin(document.querySelector(sel))", lp.sel(N1))
    assert not [r for r in lp.requests[since:] if r[1].endswith("/files-page-pin")], "פתק עם החלטה פתוחה הוסר"
    assert lp.page.query_selector(lp.sel(N1)) is not None
    assert any("מחכה להחלטה" in t for t in lp.page.evaluate("window.__toasts"))
    lp.close()


def test_opening_another_note_over_a_note_with_a_waiting_decision_keeps_the_open_one(browser, client):
    client.db.sticky_notes.docs.append(_doc(N1, "בארכיון", board_id=None, title="שם", archived_at=T0))
    client.db.sticky_notes.docs.append(_doc(N2, "אחר", board_id=None, title="שני", archived_at=T0))
    lp = _overlay_page(browser, client, "archive")
    _show_notice(lp)
    lp.page.keyboard.type("!")
    kept = lp.page.evaluate("""async (url) => { const r = await fetch(url); const d = await r.json();
        const el = window.__mgr.openOverlayNote(d.note); return el ? el.dataset.noteId : null; }""",
                            f"/api/sticky-notes/archive/{N2}")
    assert kept == N1, "הפתיחה החזירה פתק אחר — העמוד היה מסתיר את הרקע או מחליף את הפתק הפתוח"
    assert lp.page.query_selector(lp.sel(N1)) is not None and lp.page.query_selector(lp.sel(N2)) is None
    assert any("מחכה להחלטה" in t for t in lp.page.evaluate("window.__toasts"))
    lp.close()


# ---------------------------------------------------------------------------
# סבב ריוויו 2: שמירה שנדחתה, טיוטה בפירוק בלי התראה, שמירה שמחכה בסגירה, חידוש של שרשרת עצורה, ``\r\n``
# ---------------------------------------------------------------------------

def test_closing_an_open_note_whose_save_was_rejected_keeps_it_open(browser, client):
    """דחייה סופית (400) מוציאה את המטען מהתור, אבל הטקסט לא בשרת — "אין מה לשלוח" אינו "נשמר"."""
    client.db.sticky_notes.docs.append(_doc(N1, "נעוץ", files_page_pinned_at=T0))
    lp = _overlay_page(browser, client, "filesPage")
    lp.page.click(lp.sel(N1, ".sticky-note-content"))
    lp.page.wait_for_timeout(300)
    lp.page.keyboard.press("End")
    lp.reject_saves = 1
    lp.page.keyboard.type(" — שלי")
    lp.page.evaluate("() => window.__mgr.closeOverlayNote()")
    assert [a for a in lp.answers if a[2] == 400], "השמירה לא נדחתה — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    assert lp.page.query_selector(lp.sel(N1)) is not None, "הפתק נסגר עם טקסט שהשרת דחה"
    assert any("עוד לא נשמרו" in t for t in lp.page.evaluate("window.__toasts")), lp.page.evaluate("window.__toasts")
    lp.page.keyboard.type("!")
    lp.page.evaluate("() => window.__mgr.closeOverlayNote()")
    lp.page.wait_for_selector(lp.sel(N1), state="detached", timeout=8000)
    assert lp.doc(N1)["content"] == "נעוץ — שלי!"


def test_switching_away_while_a_save_is_refused_keeps_the_draft_even_without_a_notice(board):
    """הפירוק מסמן את המנהל כמת לפני שהוא מרוקן את התור, ולכן 409 בזמן הפירוק אינו מגיע לפיוס ואינו פותח
    התראה. מה שהוקלד נשמר בכל זאת, וכשהפתק מוצג שוב — הוא מוצע ברצועה, וההחלטה בידי המשתמש."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.page.keyboard.type(" — שלי")
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    since = len(board.answers)
    board.page.evaluate("async () => { await window.__mgr.destroy(); localStorage.removeItem('sticky-notes:board:%s'); %s }"
                        % (BOARD, BOARD_MANAGER))
    assert [a for a in board.answers[since:] if a[2] == 409], "הפירוק לא פגש 409 — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    board.wait_note(N1)
    bar = _wait_draft_bar(board, N1)
    assert bar["body"] == "גרסה ישנה — שלי", "מה שהוקלד אבד בפירוק"
    assert "השתנה בשרת" in bar["status"], bar
    assert board.textarea(N1) == "גרסה חדשה מהסוכן", "התיבה אינה מציגה את מה שהשרת מחזיק"
    assert board.doc(N1)["content"] == "גרסה חדשה מהסוכן"


def test_closing_the_tab_with_an_edit_queued_behind_a_save_in_flight_asks_first(board):
    """שמירה אחת בכל רגע: עריכה שהוקלדה בזמן ששמירה באוויר מחכה לתשובה שהעמוד הנסגר לא יקבל. הדפדפן שואל,
    והעמוד שנשאר חי שולח אותה כשהתשובה מגיעה."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.hold_saves = True
    board.page.keyboard.type(" א")
    _wait_until(board, lambda: len(board.held_saves) >= 1, what="השמירה הראשונה יצאה")
    board.page.keyboard.type(" ב")
    board.page.wait_for_timeout(800)  # ה-debounce עבר, והמסלול המרוכז דילג על הפתק שבאוויר
    assert len(board.held_saves) == 1
    assert _try_to_close(board) == ["beforeunload"]
    # העמוד נשאר, והעריכה עדיין בתור — היא לא נשלחה בסגירה ולא נזרקה. מה שקורה אחרי הביטול (התשובה מגיעה,
    # והעריכה יוצאת) אינו נבדק כאן: נמדד שאחרי ``page.close(run_before_unload=True)`` שבוטל, Playwright אינו
    # מעביר יותר אף בקשה של העמוד — גם ``fetch`` חדש נגמר ב-timeout — ולכן ההמשך אינו מייצג דפדפן אמיתי.
    assert board.page.evaluate("(id) => window.__mgr._pending.get(id).content", N1) == "גרסה ישנה א ב"
    board.release_saves()


def test_a_return_to_the_tab_after_a_stop_is_not_swallowed_by_the_poll_in_flight(board):
    """``stop()`` בזמן שסבב באוויר, ואז חזרה ללשונית (``pollNow``) — הסבב שבאוויר נזרק, והחזרה רצה כשהוא נגמר.
    בלי חזרה כזו — נשארים עצורים (``test_a_stop_while_a_poll_is_in_flight_is_not_undone_by_its_answer``)."""
    result = board.page.evaluate("""async () => {
        let calls = 0, release = null;
        const chain = window.VisiblePoll.create({ name: 'renew-test', minMs: 50, maxMs: 200,
          run: async () => { calls += 1; if (calls === 1) { await new Promise((r) => { release = r; }); } return 50; } });
        chain.start();
        chain.stop();
        chain.pollNow();
        release();
        await new Promise((r) => setTimeout(r, 300));
        const out = { renewed: calls >= 2, stopped: chain.stopped };
        chain.destroy();
        return out;
    }""")
    assert result == {"renewed": True, "stopped": False}, result


def test_a_note_written_with_crlf_updates_without_a_notice(browser, client):
    """השרת שומר את הגוף כמו שנשלח, וסוכן יכול לכתוב ``\\r\\n``; התיבה מחזירה ``\\n`` (HTML Standard, נמדד).
    השוואה בלי נרמול ראתה בפתק כזה "שינוי מקומי" מהרגע שנטען — ועדכון ממקום אחר העלה עליו התראה."""
    client.db.sticky_notes.docs.append(_doc(N1, "שורה\r\nשנייה"))
    lp = LivePage(browser, client, BOARD_MANAGER)
    lp.wait_note(N1)
    lp.agent_writes(N1, "חדש\r\nגוף")
    lp.poll_now()
    lp.page.wait_for_function("(sel) => document.querySelector(sel).value === 'חדש\\nגוף'",
                              arg=lp.sel(N1, ".sticky-note-content"))
    assert lp.page.query_selector(lp.sel(N1, ".sticky-note-remote")) is None, "התראה על פתק שאיש לא נגע בו"
    assert not lp.errors, lp.errors


def test_a_task_toggle_after_a_rejected_save_keeps_the_text_and_sends_nothing(browser, client):
    """דחייה סופית מוציאה את המטען מהתור, והטקסט נשאר רק במסך. סימון משימה אחריה היה רץ על הגוף שבשרת, ותשובת
    השרת הייתה מחליפה את מה שהמשתמש כתב."""
    client.db.sticky_notes.docs.append(_doc(N1, "- [ ] משימה\nטקסט"))
    lp = LivePage(browser, client, BOARD_MANAGER)
    lp.wait_note(N1)
    row = lp.page.evaluate(ROW_JS, [lp.sel(N1), "טקסט"])
    lp.page.mouse.click(row["x"], row["y"])
    lp.page.wait_for_timeout(300)
    lp.page.keyboard.press("Control+End")
    lp.reject_saves = 1
    lp.page.keyboard.type(" שלי")
    lp.page.locator(lp.sel(N1, ".sticky-note-content")).blur()
    _wait_until(lp, lambda: [a for a in lp.answers if a[2] == 400], what="השמירה נדחתה")
    lp.page.wait_for_timeout(400)
    since = len(lp.requests)
    lp.page.click(lp.sel(N1, 'input[type="checkbox"][data-task-index="0"]'))
    lp.page.wait_for_timeout(800)
    assert not [r for r in lp.requests[since:] if r[1].endswith("/task")], "סימון נשלח על גוף שאינו מה שבמסך"
    assert lp.textarea(N1) == "- [ ] משימה\nטקסט שלי"
    assert lp.doc(N1)["content"] == "- [ ] משימה\nטקסט"
    assert not lp.errors, lp.errors
    lp.close()


def test_a_return_that_came_before_the_stop_does_not_undo_it(board):
    """חזרה ללשונית בזמן שהשרשרת חיה נענית בסבב שבאוויר. ``stop()`` שבא אחריה — עוצר: התשובה נזרקת, ואין חידוש."""
    result = board.page.evaluate("""async () => {
        let calls = 0, release = null;
        const chain = window.VisiblePoll.create({ name: 'renew-test-2', minMs: 50, maxMs: 200,
          run: async () => { calls += 1; if (calls === 1) { await new Promise((r) => { release = r; }); } return 50; } });
        chain.start();
        chain.pollNow();
        chain.stop();
        release();
        await new Promise((r) => setTimeout(r, 300));
        const out = { calls, stopped: chain.stopped };
        chain.destroy();
        return out;
    }""")
    assert result == {"calls": 1, "stopped": True}, result


def test_a_draft_whose_text_already_landed_shows_no_notice(board):
    """השמירה בפירוק נכתבה בשרת, והתשובה עליה אבדה. הטיוטה נשמרת (השרת לא אישר אותה למנהל), אבל כשהפתק מוצג
    שוב השרת מחזיק בדיוק את מה שבמסך — ואין על מה להחליט."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.drop_save_responses = 1
    board.page.keyboard.type(" — שלי")
    board.page.evaluate("async () => { await window.__mgr.destroy(); localStorage.removeItem('sticky-notes:board:%s'); }" % BOARD)
    assert board.page.evaluate(DRAFT_JS, N1) is not None, \
        "לא נשמרה טיוטה — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    board.page.evaluate("() => { %s }" % BOARD_MANAGER)
    board.wait_note(N1)
    board.page.wait_for_timeout(1500)
    assert board.doc(N1)["content"] == "גרסה ישנה — שלי"
    assert board.textarea(N1) == "גרסה ישנה — שלי"
    assert board.page.query_selector(board.sel(N1, ".sticky-note-remote")) is None, "התראה על הטקסט של המשתמש עצמו"


# ---------------------------------------------------------------------------
# טיוטה שמחכה להחלטה — שורדת סגירה ופתיחה מחדש של העמוד
# ---------------------------------------------------------------------------

#: הטיוטה האחרונה של הפתק במאגר (JSON), או ``null``. מפתח לכל טיוטה — ``sticky-notes:held-draft:<פתק>:<טיוטה>`` —
#: ולכן מחפשים לפי הקידומת, כמו ``_listHeldDrafts``.
DRAFT_JS = """(id) => { const exact = 'sticky-notes:held-draft:' + id; let best = null;
  for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i);
    if (k === exact || k.startsWith(exact + ':')) { const v = localStorage.getItem(k);
      if (!best || JSON.parse(v).ts > JSON.parse(best).ts) best = v; } }
  return best; }"""
DRAFT_KEYS_JS = """(id) => { const exact = 'sticky-notes:held-draft:' + id; const out = [];
  for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i);
    if (k === exact || k.startsWith(exact + ':')) out.push(k); } return out; }"""


def test_a_waiting_decision_survives_closing_and_reopening_the_page(board):
    """דווח בשימוש: עדכון מהשרת בזמן עריכה, הקלדה, סגירת הלשונית ופתיחה מחדש — מה שהוקלד נעלם, והגרסה מהשרת
    נטענה בלי בחירה. הטיוטה חיה רק בזיכרון של הלשונית, כי השמירה לשרת מוחזקת כשבחירה ממתינה. אחרי פתיחה מחדש היא
    מוצעת ברצועה, מול הגרסה שבשרת."""
    _show_notice(board)
    board.page.keyboard.type("!")
    local = board.textarea(N1)
    # הטיוטה נכתבת כבר בהקלדה — לא רק באירוע סגירה, שאולי לא יגיע (לשונית שנהרגת ברקע בטאבלט).
    stored = json.loads(board.page.evaluate(DRAFT_JS, N1) or "null")
    assert stored and stored["local"]["content"] == local, stored
    sent = len(board.sent)
    board.reopen()
    board.wait_note(N1)
    bar = _wait_draft_bar(board, N1)
    assert bar["body"] == local, "מה שהוקלד אינו מוצע אחרי פתיחה מחדש"
    assert board.textarea(N1) == "עדכון", "התיבה אינה מציגה את מה שהשרת מחזיק"
    assert board.doc(N1)["content"] == "עדכון", "הטיוטה נשמרה מעל העדכון בלי בחירה"
    # הוויתור מוחק את הטיוטה ואינו כותב לשרת — ובפתיחה הבאה אין מה להחליט.
    board.page.click(board.sel(N1, DRAFT_DISCARD))
    _wait_no_draft_bar(board, N1)
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == [], "טיוטה שוויתרו עליה נשארה באחסון"
    board.page.wait_for_timeout(800)
    board.reopen()
    board.wait_note(N1)
    board.page.wait_for_timeout(1200)
    assert board.page.query_selector(board.sel(N1, ".sticky-note-draft")) is None
    assert board.textarea(N1) == "עדכון"
    assert board.doc(N1)["content"] == "עדכון"
    assert not board.sent[sent:], f"ויתור על טיוטה כתב לשרת: {board.sent[sent:]}"


def test_saving_the_draft_after_reopening_saves_it_and_clears_it(board):
    _show_notice(board)
    board.page.keyboard.type("!")
    local = board.textarea(N1)
    board.reopen()
    board.wait_note(N1)
    _wait_draft_bar(board, N1)
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, local)
    _wait_no_draft_bar(board, N1)
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == []
    assert board.textarea(N1) == local
    board.reopen()
    board.wait_note(N1)
    board.page.wait_for_timeout(1200)
    assert board.page.query_selector(board.sel(N1, ".sticky-note-draft")) is None
    assert board.textarea(N1) == local


def test_a_draft_without_local_changes_is_not_kept(board):
    """התראה בלי שינוי מקומי — אין מה לאבד: אין טיוטה, וגם הקלדה שחזרה לבסיס מוחקת אותה."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    board.poll_now()
    board.page.wait_for_selector(board.sel(N1, ".sticky-note-remote"), timeout=8000)
    assert board.page.evaluate(DRAFT_JS, N1) is None
    board.page.keyboard.press("End")
    board.page.keyboard.type("!")
    assert board.page.evaluate(DRAFT_JS, N1) is not None
    board.page.keyboard.press("Backspace")
    assert board.page.evaluate(DRAFT_JS, N1) is None, "הטקסט חזר לבסיס — אין מה לשמור"


def test_a_draft_is_compared_with_the_server_not_with_the_cache(board):
    """הקאש ישן מהשרת: העדכון שהעלה את ההתראה לא נכנס אליו. הכרעה מולו הייתה אומרת "השרת לא השתנה" על פתק שהשתנה.
    לכן בציור מהקאש הטיוטה מוצגת בלי שאפשר לשמור אותה, ורק הרשימה מהשרת מכריעה מה היא משנה ומה השתנה מאז."""
    _show_notice(board)
    board.page.keyboard.type("!")
    local = board.textarea(N1)
    board.hold_list = True
    since = len(board.requests)
    board.reopen()
    board.wait_note(N1)  # מהקאש
    _wait_draft_bar(board, N1, ready=False)
    board.page.wait_for_timeout(1500)  # מעבר ל-debounce של השמירה
    assert board.held, "הרשימה לא נעצרה — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    assert not _saves(board, since), "הטיוטה נשלחה על סמך הקאש"
    bar = _draft_bar(board, N1)
    assert bar["saveOff"] is True, "אפשר לשמור טיוטה שנבדקה רק מול הקאש"
    assert "בודק מה שמור בשרת" in bar["status"] and "השתנה בשרת" not in bar["status"], bar
    # וגם לא בחירה על הקאש: "עדכן" היה מחיל גרסה ישנה מזו שבשרת.
    assert board.page.query_selector(board.sel(N1, ".sticky-note-remote")) is None, "התראה על גרסה מהקאש"
    assert board.page.evaluate(DRAFT_JS, N1) is not None, "הטיוטה נצרכה מול הקאש"
    board.release_list()
    bar = _wait_draft_bar(board, N1)
    assert bar["body"] == local and "השתנה בשרת" in bar["status"], bar
    assert board.textarea(N1) == "עדכון"
    assert not [a for a in board.answers if a[2] == 409], board.answers


def test_hiding_the_tab_keeps_the_draft_even_when_the_edit_skipped_the_save_queue(board):
    """שכבת הביטחון: עריכה שלא עברה ב-``_queueSave`` (כאן — השמה ישירה לתיבה, בלי ``input``) נכתבת לטיוטה
    כשהלשונית מוסתרת, ולכן שורדת סגירה."""
    _show_notice(board)
    board.page.eval_on_selector(board.sel(N1, ".sticky-note-content"), "t => { t.value = t.value + ' — בלי input'; }")
    assert board.page.evaluate(DRAFT_JS, N1) is None, "בלי עריכה דרך התור לא אמורה להיות טיוטה — הבדיקה אינה בודקת"
    board.page.evaluate("""() => {
        Object.defineProperty(document, 'visibilityState', { get: () => 'hidden', configurable: true });
        document.dispatchEvent(new Event('visibilitychange')); }""")
    stored = json.loads(board.page.evaluate(DRAFT_JS, N1) or "null")
    assert stored and stored["local"]["content"].endswith(" — בלי input"), stored


def test_a_decision_raised_by_a_refused_save_keeps_the_draft_at_once(board):
    """ההתראה יכולה להופיע כשהטקסט כבר שונה — 409 על שמירה של מסך ישן. הטיוטה נכתבת ברגע שההתראה מופיעה, ולא
    רק בעריכה הבאה."""
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    board.fail_note_get = 1  # הרענון בכניסה לעריכה נכשל, וההקלדה על הגרסה הישנה
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.keyboard.press("End")
    board.page.keyboard.type(" + שלי")
    board.page.wait_for_selector(board.sel(N1, ".sticky-note-remote"), timeout=8000)
    stored = json.loads(board.page.evaluate(DRAFT_JS, N1) or "null")
    assert stored and stored["local"]["content"] == "גרסה ישנה + שלי", stored


# ---------------------------------------------------------------------------
# סבב ריוויו: מפתח לכל טיוטה, שחזור בשני שלבים מהקאש, ואחסון חסום
# ---------------------------------------------------------------------------

def test_a_clean_tab_does_not_delete_the_draft_of_the_tab_where_you_typed(board):
    """שתי לשוניות על אותו פתק. בלשונית א' הוקלד בזמן שבחירה ממתינה; בלשונית ב' הפתק נקי, וההתראה מופיעה גם שם.
    עד היום שתיהן כתבו ומחקו מפתח אחד לפתק — והלשונית הנקייה מחקה את הטיוטה של א'. לשונית א' שנהרגת ברקע אחרי
    זה (בלי אירוע) איבדה את מה שהוקלד."""
    tab_b = board.new_tab()
    tab_b.wait_for_selector(board.sel(N1))
    # לשונית ב': בעריכה לפני שהעדכון מגיע, בלי הקלדה — כשהוא מגיע ההתראה מופיעה, והפתק נקי.
    tab_b.click(board.sel(N1, ".sticky-note-content"))
    tab_b.wait_for_timeout(400)
    _show_notice(board)
    board.page.keyboard.type("!")
    local = board.textarea(N1)
    assert tab_b.evaluate("(id) => window.__mgr.notes.get(id).editing === true", N1), \
        "לשונית ב' יצאה מעריכה — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    board.poll_now(tab_b)
    tab_b.wait_for_selector(board.sel(N1, ".sticky-note-remote"), timeout=8000)
    stored = json.loads(board.page.evaluate(DRAFT_JS, N1) or "null")
    assert stored and stored["local"]["content"] == local, "הלשונית הנקייה מחקה את הטיוטה של הלשונית שבה הוקלד"
    # והבחירה בלשונית א' מוחקת רק את הטיוטה שלה.
    board.page.click(board.sel(N1, ".sticky-note-remote-update"))
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == []
    tab_b.close()


def test_a_note_with_a_waiting_draft_is_locked_and_typing_changes_neither_the_note_nor_the_draft(board):
    """**התיבה נעולה כל עוד טיוטה מחכה** — כבר בציור מהקאש, לפני שהשרת ענה. מה שהיה מוקלד בה לא היה נשמר עד ההחלטה,
    וההחלטה הייתה מוחקת אותו. הקלדה אינה משנה את התיבה, אינה נשלחת, ואינה נכתבת מעל הטיוטה שמחכה."""
    _show_notice(board)
    board.page.keyboard.type("!")
    local = board.textarea(N1)
    board.hold_list = True
    since = len(board.requests)
    board.reopen()
    board.wait_note(N1)
    assert board.held, "הרשימה לא נעצרה — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    _wait_draft_bar(board, N1, ready=False)
    # אחרי הפתיחה מחדש: הלשונית שנסגרה, שבה הטקסט הוקלד, עוד כתבה את הטיוטה שלה בסגירה.
    stored = board.page.evaluate(STORED_DRAFTS_JS, N1)
    assert len(stored) == 1, stored
    shown = board.textarea(N1)
    assert shown != local, "בטעינה מהקאש הטיוטה נכנסה לתיבה"
    # הרענון בכניסה לעריכה הוא קריאה טרייה שהייתה מכריעה על הטיוטה — כאן הוא נכשל, כדי לבדוק את ההמתנה עצמה.
    board.fail_note_get = 1
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.keyboard.press("Control+End")
    board.page.keyboard.type("?")
    board.page.wait_for_timeout(1200)
    assert board.textarea(N1) == shown, "הקלדה שינתה תיבה נעולה"
    assert not _saves(board, since), "נשלחה שמירה מפתק שטיוטה מחכה בו"
    assert board.page.evaluate(STORED_DRAFTS_JS, N1) == stored, "הטיוטה שמחכה השתנתה"
    board.release_list()
    bar = _wait_draft_bar(board, N1)
    assert bar["body"] == local
    assert board.textarea(N1) == "עדכון"
    assert board.doc(N1)["content"] == "עדכון"
    assert board.page.evaluate(STORED_DRAFTS_JS, N1) == stored


def test_blocked_browser_storage_does_not_stop_the_save_when_the_tab_is_hidden(browser, client):
    """כשהאחסון חסום, ה-getter של ``localStorage`` זורק (HTML Standard). הבדיקה שלו ישבה מחוץ ל-``try``, והזריקה
    עצרה את השמירה בהסתרת הלשונית — גם של פתק אחר, שאין לו שום קשר לטיוטה."""
    client.db.sticky_notes.docs.append(_doc(N1, "גוף"))
    client.db.sticky_notes.docs.append(_doc(N2, "שני", position_x=420))
    lp = LivePage(browser, client, BOARD_MANAGER)
    lp.wait_note(N1)
    lp.wait_note(N2)
    _show_notice(lp)
    lp.page.keyboard.type("!")
    # פתק שני עם שינוי בתור — הוא שייצא בהסתרה, או לא.
    lp.page.click(lp.sel(N2, ".sticky-note-content"))
    lp.page.wait_for_timeout(300)
    lp.page.keyboard.press("End")
    lp.page.keyboard.type(" — שלי")
    lp.page.evaluate("""() => {
        Object.defineProperty(window, 'localStorage', { configurable: true,
          get() { throw new DOMException('The operation is insecure.', 'SecurityError'); } });
        Object.defineProperty(document, 'visibilityState', { get: () => 'hidden', configurable: true });
        document.dispatchEvent(new Event('visibilitychange'));
        // לשונית שנסגרת אינה מגיעה ל-debounce: רק מה שיצא בהסתרה עצמה נשמר. מבטלים אותו, כדי שהבדיקה תמדוד רק
        // את השמירה של ההסתרה.
        window.__mgr._saveDebounced.cancel();
        if (window.__mgr._autoFlushTimer) { clearInterval(window.__mgr._autoFlushTimer); window.__mgr._autoFlushTimer = null; } }""")
    lp.wait_saved(N2, "שני — שלי")
    assert not lp.errors, lp.errors
    assert any("storage is not available" in text for kind, text in lp.console if kind == "warning")
    lp.close()


def test_a_draft_kept_in_the_previous_key_format_is_offered_and_cleared(board):
    """מפתח בלי מזהה טיוטה — הצורה שהגרסה הקודמת כתבה. טיוטה כזו אולי מחכה בדפדפן, והיא מוצעת ונמחקת כמו כל טיוטה."""
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    draft = {"v": 1, "ts": 0, "base": {"content": "גרסה ישנה", "title": "", "updated_at": T0.isoformat()},
             "local": {"content": "גרסה ישנה + מהגרסה הקודמת", "title": ""}}
    board.page.evaluate("""([id, raw]) => { const d = JSON.parse(raw); d.ts = Date.now();
        localStorage.setItem('sticky-notes:held-draft:' + id, JSON.stringify(d)); }""",
                        [N1, json.dumps(draft, ensure_ascii=False)])
    board.reopen()
    board.wait_note(N1)
    bar = _wait_draft_bar(board, N1)
    assert bar["body"] == "גרסה ישנה + מהגרסה הקודמת", bar
    assert board.textarea(N1) == "גרסה חדשה מהסוכן"
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, "גרסה ישנה + מהגרסה הקודמת")
    _wait_no_draft_bar(board, N1)
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == []



def test_two_tabs_that_both_typed_keep_two_drafts(board):
    """שתי לשוניות, ובשתיהן הוקלד טקסט שונה בזמן שבחירה ממתינה. מפתח אחד לפתק היה משאיר רק את מי שכתב אחרון."""
    tab_b = board.new_tab()
    tab_b.wait_for_selector(board.sel(N1))
    tab_b.click(board.sel(N1, ".sticky-note-content"))
    tab_b.wait_for_timeout(400)
    _show_notice(board)
    board.page.keyboard.type("!")
    board.poll_now(tab_b)
    tab_b.wait_for_selector(board.sel(N1, ".sticky-note-remote"), timeout=8000)
    tab_b.keyboard.press("End")
    tab_b.keyboard.type("?")
    texts = sorted(json.loads(v)["local"]["content"] for v in board.page.evaluate(
        "(id) => { const out = []; for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i);"
        " if (k.startsWith('sticky-notes:held-draft:' + id)) out.push(localStorage.getItem(k)); } return out; }", N1))
    assert texts == sorted([board.textarea(N1), tab_b.eval_on_selector(board.sel(N1, ".sticky-note-content"), "e => e.value")]), texts
    tab_b.close()


def test_a_draft_found_in_the_browser_is_not_saved_by_itself(board):
    """**הכרעת המשתמש, דצמבר 2026.** טיוטה שנשמרה בפירוק אחרי שמירה שנכשלה, והשרת לא השתנה מאז. עד התיקון הטעינה הבאה
    החזירה אותה לתיבה ושמרה אותה בלי לשאול — וכך טקסט זר שהגיע לתיבות נשמר לפתקים. היום היא מוצגת ברצועה, התיבה מציגה
    את מה שהשרת מחזיק, ושום דבר אינו נשלח עד "שמור טיוטה"."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.fail_saves = 50
    board.page.keyboard.type(" — שלי")
    board.page.evaluate("async () => { await window.__mgr.destroy(); localStorage.removeItem('sticky-notes:board:%s'); }" % BOARD)
    stored = board.page.evaluate(STORED_DRAFTS_JS, N1)
    assert len(stored) == 1, "לא נשמרה טיוטה — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    board.fail_saves = 0
    sent = len(board.sent)
    board.page.evaluate("() => { %s }" % BOARD_MANAGER)
    board.wait_note(N1)
    board.page.wait_for_timeout(4500)  # ה-debounce, וגם סבב של השמירה הכפויה ברקע (3.5 שניות)
    # קודם מה שהגיע לשרת — זה הבאג; הרצועה נבדקת אחריו.
    assert not board.sent[sent:], f"טיוטה נשלחה בלי החלטה: {board.sent[sent:]}"
    assert board.doc(N1)["content"] == "גרסה ישנה"
    assert board.page.evaluate(STORED_DRAFTS_JS, N1) == stored, "הטיוטה שמחכה השתנתה או נמחקה בלי החלטה"
    bar = _wait_draft_bar(board, N1)
    assert bar["text"] == "נמצאה טיוטה מקומית לפתק הזה. היא עדיין לא נשמרה בשרת.", bar
    assert bar["body"] == "גרסה ישנה — שלי" and "השתנה בשרת" not in bar["status"], bar
    assert board.textarea(N1) == "גרסה ישנה", "הטיוטה נכנסה לתיבה"
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, "גרסה ישנה — שלי")
    _wait_no_draft_bar(board, N1)
    assert _sent_texts(board, N1, sent) == ["גרסה ישנה — שלי"]
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == []
    assert board.textarea(N1) == "גרסה ישנה — שלי"


def test_the_poll_checks_a_waiting_draft_against_the_server_when_the_list_failed(board):
    """הרשימה מהשרת נכשלה בטעינה: הפתק מוצג מהקאש עם הטיוטה, והדגימה — שמושכת פתק שהטיוטה שלו עוד לא נבדקה מול השרת,
    גם כשהשמירות שלו מוחזקות — היא הקריאה הטרייה שמכריעה."""
    _show_notice(board)
    board.page.keyboard.type("!")
    local = board.textarea(N1)
    board.fail_list = 1
    board.reopen()
    board.wait_note(N1)
    # הדגימה הראשונה רצה מיד אחרי הטעינה (שנכשלה), ומושכת את הפתק.
    bar = _wait_draft_bar(board, N1)
    assert board.fail_list == 0, "הרשימה לא נכשלה — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    assert bar["body"] == local and "השתנה בשרת" in bar["status"], bar
    assert board.textarea(N1) == "עדכון"


def test_entering_edit_on_a_draft_from_the_cache_checks_it_against_the_server_right_away(board):
    """הרענון בכניסה לעריכה הוא קריאה טרייה מהשרת, ולכן גם הוא מכריע על הטיוטה — בלי לחכות לרשימה."""
    _show_notice(board)
    board.page.keyboard.type("!")
    local = board.textarea(N1)
    board.hold_list = True
    board.reopen()
    board.wait_note(N1)
    bar = _wait_draft_bar(board, N1, ready=False)
    assert board.held and bar["saveOff"] is True, bar
    board.page.click(board.sel(N1, ".sticky-note-content"))
    bar = _wait_draft_bar(board, N1)
    assert board.held, "הקריאה הטרייה הגיעה מהרשימה ולא מהרענון — הבדיקה אינה בודקת את מה שהיא מתיימרת"
    assert bar["body"] == local and board.textarea(N1) == "עדכון", bar
    board.release_list()


# ---------------------------------------------------------------------------
# פתק חדש מהשרת עולה למעלה; טיוטה שמחכה לשרת אינה נתקעת; שחזור מעביר למפתח חדש; סדר בין טיוטות
# ---------------------------------------------------------------------------

TOP_AT_JS = """([x, y]) => { const el = document.elementFromPoint(x, y);
  const note = el && el.closest('.sticky-note'); return note ? note.dataset.noteId : null; }"""


def test_a_new_note_from_the_server_lands_above_the_notes_you_touched(board):
    """דווח בשימוש: פתק שסוכן יצר הופיע מתחת לפתק שנגעו בו באותו מקום, ורק אחרי רענון עלה. פתק חדש תמיד למעלה —
    כך מזהים שנוצר פתק שעוד לא טיפלו בו. ופתק קיים שהתעדכן ממקום אחר אינו קופץ מעל."""
    board.page.click(board.sel(N1, ".sticky-note-content"))  # נגיעה — הפתק עולה (``_raiseToFront``)
    board.page.mouse.click(1000, 700)
    assert board.page.evaluate("(id) => window.__mgr.notes.get(id).stackRank", N1) > 0, "הנגיעה לא העלתה — הבדיקה אינה בודקת"
    board.db.sticky_notes.docs.append(_doc(N2, "פתק חדש מהסוכן", position_x=60, position_y=60, updated_at=_stored_now()))
    board.poll_now()
    board.wait_note(N2)
    box = board.page.eval_on_selector(board.sel(N2), "e => { const r = e.getBoundingClientRect(); return [r.left + 40, r.top + 40]; }")
    assert board.page.evaluate(TOP_AT_JS, box) == N2, "הפתק החדש נכנס מתחת לפתק שנגעו בו"
    board.agent_writes(N1, "הפתק הקיים התעדכן")
    board.poll_now()
    board.page.wait_for_function("(sel) => document.querySelector(sel).value === 'הפתק הקיים התעדכן'",
                                 arg=board.sel(N1, ".sticky-note-content"))
    assert board.page.evaluate(TOP_AT_JS, box) == N2, "פתק קיים שהתעדכן קפץ מעל הפתק החדש"


def test_a_draft_of_a_note_that_was_deleted_stays_until_you_give_it_up(board):
    """טיוטה שמוצגת מהקאש, והפתק — היחיד בלוח — נמחק. הדגימה אינה מכירה אף פתק מהמסך, ולכן אינה בודקת חסרים; פתק שטיוטה
    מחכה בו נבדק ישירות. 404 אומר שלשמירה אין לאן להגיע: "שמור טיוטה" מושבת, **והטיוטה נשארת** — הטקסט שלה מוצג, ורק
    המשתמש מוותר עליה. עד דצמבר 2026 היא נמחקה כאן לבד."""
    _show_notice(board)
    board.page.keyboard.type("!")
    local = board.textarea(N1)
    board.db.sticky_notes.docs[:] = []  # נמחק לפני הפתיחה מחדש — הדגימה הראשונה כבר לא מכירה אותו
    board.fail_list = 1
    board.reopen()
    board.wait_note(N1)  # מהקאש, עם הטיוטה
    board.page.wait_for_function("() => !!window.__mgr._livePoll", timeout=8000)
    board.poll_now()
    bar = _wait_draft_status(board, N1, "נמחק בשרת")
    assert bar["saveOff"] is True and bar["discardOff"] is False, bar
    assert bar["body"] == local, "הטקסט של הטיוטה אינו מוצג"
    assert len(board.page.evaluate(DRAFT_KEYS_JS, N1)) == 1, "טיוטה של פתק שנמחק נמחקה בלי החלטה"
    sent = len(board.sent)
    board.page.click(board.sel(N1, DRAFT_DISCARD))
    _wait_no_draft_bar(board, N1)
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == []
    assert board.page.evaluate("(id) => window.__mgr._isSaveHeld(id)", N1) is False
    assert not board.sent[sent:], board.sent[sent:]


def test_a_404_on_entering_edit_keeps_the_draft_and_says_the_note_is_gone(board):
    _show_notice(board)
    board.page.keyboard.type("!")
    board.hold_list = True
    board.reopen()
    board.wait_note(N1)
    board.db.sticky_notes.docs[:] = []
    board.page.click(board.sel(N1, ".sticky-note-content"))
    bar = _wait_draft_status(board, N1, "נמחק בשרת")
    assert bar["saveOff"] is True, bar
    board.release_list()
    board.page.wait_for_timeout(600)
    # הרשימה שהגיעה אחר כך — ריקה — אינה מורידה פתק שטיוטה מחכה בו, ואינה נוגעת בטיוטה.
    assert "נמחק בשרת" in _draft_bar(board, N1)["status"]
    assert len(board.page.evaluate(DRAFT_KEYS_JS, N1)) == 1, "טיוטה של פתק שנמחק נמחקה בלי החלטה"


@pytest.mark.parametrize("button", [DRAFT_SAVE, DRAFT_DISCARD])
def test_a_draft_that_changed_since_it_was_shown_is_shown_again_and_the_click_is_not_used(board, button):
    """הכרעת המשתמש: ההחלטה היא על הטיוטה **שהוצגה**. הלשונית שכתבה אותה עוד פתוחה, וכתבה בינתיים גרסה חדשה תחת אותו
    מפתח. הלחיצה אינה שומרת את החדשה (המשתמש לא ראה אותה), אינה שומרת את הישנה (היא כבר אינה הטיוטה), ואינה מוחקת:
    מה שבאחסון מוצג מחדש, והמשתמש מחליט שוב על מה שהוא רואה."""
    key = _seed_draft(board, N1, "טיוטה א")
    board.reopen()
    board.wait_note(N1)
    assert _wait_draft_bar(board, N1)["body"] == "טיוטה א"
    board.page.evaluate("""([key, text]) => { const d = JSON.parse(localStorage.getItem(key)); d.local.content = text;
        d.ts = Date.now(); d.at = d.ts; localStorage.setItem(key, JSON.stringify(d)); }""", [key, "טיוטה ב"])
    sent = len(board.sent)
    board.page.click(board.sel(N1, button))
    bar = _wait_draft_status(board, N1, "השתנתה בינתיים")
    assert bar["body"] == "טיוטה ב", bar
    board.page.wait_for_timeout(800)
    assert not board.sent[sent:], f"הלחיצה שמרה טיוטה שהמשתמש לא ראה: {board.sent[sent:]}"
    assert board.doc(N1)["content"] == "גרסה ישנה"
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == [key], "הלחיצה מחקה טיוטה שהמשתמש לא ראה"
    # ועכשיו, על מה שמוצג — הלחיצה עובדת.
    board.page.click(board.sel(N1, button))
    _wait_no_draft_bar(board, N1)
    if button == DRAFT_SAVE:
        board.wait_saved(N1, "טיוטה ב")
        assert _sent_texts(board, N1, sent) == ["טיוטה ב"]
    else:
        assert not board.sent[sent:], board.sent[sent:]
        assert board.doc(N1)["content"] == "גרסה ישנה"
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == []


def test_drafts_written_in_the_same_millisecond_are_ordered_reliably(board):
    """שתי טיוטות לאותו פתק עם אותו ``ts`` (אלפיות): הסדר לפי ``at``, ברזולוציה של תת-אלפית — ולא לפי הסדר שבו
    הדפדפן מונה את המפתחות. בודקים בשני הכיוונים, כדי שסדר המנייה לא יעבור במקרה."""
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    seed = """([id, newerKey, olderKey]) => {
        for (let i = localStorage.length - 1; i >= 0; i--) { const k = localStorage.key(i);
          if (k.startsWith('sticky-notes:held-draft:')) localStorage.removeItem(k); }
        const base = { content: 'גרסה ישנה', title: '', updated_at: '%s' };
        const ts = Date.now();
        // הישנה נכתבת ראשונה, כמו במציאות — כך גם סדר הכתיבה אינו מה שמכריע.
        localStorage.setItem('sticky-notes:held-draft:' + id + ':' + olderKey,
          JSON.stringify({ v: 1, ts, at: ts + 0.25, base, local: { content: 'הישנה', title: '' } }));
        localStorage.setItem('sticky-notes:held-draft:' + id + ':' + newerKey,
          JSON.stringify({ v: 1, ts, at: ts + 0.75, base, local: { content: 'החדשה', title: '' } })); }""" % T0.isoformat()
    for newer, older in (("a", "z"), ("z", "a")):
        # הלשונית שנסגרת אינה כותבת טיוטה משלה לפתק שטיוטה מחכה בו, ולכן אין מה שיתערבב בטיוטות שזורעים כאן.
        board.page.evaluate(seed, [N1, newer, older])
        board.reopen()
        board.wait_note(N1)
        bar = _wait_draft_bar(board, N1)
        assert bar["body"] == "החדשה", (newer, older, bar)
        assert sorted(board.page.evaluate(DRAFT_KEYS_JS, N1)) == sorted(
            f"sticky-notes:held-draft:{N1}:{k}" for k in (newer, older)), "ההצגה מחקה טיוטה"


# ---------------------------------------------------------------------------
# פתק גדול: keepalive רק כשהגוף נכנס במכסה, וטקסט שלא ישרוד סגירה נשמר כטיוטה
# ---------------------------------------------------------------------------
#
# לבקשות keepalive יש מכסה משותפת של 64KiB לכל מה שבאוויר (Fetch Standard, 4.6 צעד 10). עד נובמבר 2026 כל שמירה
# יצאה עם keepalive, וגוף מעל המכסה **לא יצא מהעמוד בכלל** — ``Failed to fetch``, והשרת לא ראה כלום. כרומיום אוכף
# את המכסה לפני שהבקשה מגיעה ל-``page.route``, ולכן הבדיקות כאן רואות בדיוק מה שהמשתמש ראה.

def _paste(lp, nid, text):
    """הדבקה: בחירת הכול ו-``insert_text`` — אירוע ``input`` אחד, כמו הדבקה אמיתית ולא הקלדה של תו אחרי תו."""
    lp.page.click(lp.sel(nid, ".sticky-note-content"))
    lp.page.wait_for_timeout(400)
    lp.page.keyboard.press("Control+A")
    lp.page.keyboard.insert_text(text)


def _save_failures(lp):
    return [text for kind, text in lp.console if "save note failed" in text]


def _set_visibility(lp, state):
    lp.page.evaluate("""(state) => {
        Object.defineProperty(document, 'visibilityState', { get: () => state, configurable: true });
        document.dispatchEvent(new Event('visibilitychange')); }""", state)


def test_a_full_note_of_the_heaviest_character_is_saved_through_the_page(board):
    """**הצרכן האמיתי, מקצה לקצה.** ``MAX_NOTE_CHARS`` אימוג'י (ארבעה בתים לתו) הם הגוף הגדול ביותר שפתק חוקי יכול
    לשלוח. הדף שולח אותו, והשרת — הראוט האמיתי — מפענח ושומר אותו בדיוק. עד נובמבר 2026 הבקשה לא יצאה מהדף
    (keepalive מעל המכסה), וגם אילו יצאה — השרת היה דוחה אותה כ-``invalid_content_b64``."""
    from sticky_notes_target import MAX_NOTE_CHARS

    text = "😀" * MAX_NOTE_CHARS
    _paste(board, N1, text)
    board.page.locator(board.sel(N1, ".sticky-note-content")).blur()
    board.wait_saved(N1, text, timeout_s=15.0)
    assert len(board.doc(N1)["content"]) == MAX_NOTE_CHARS
    assert not _save_failures(board), _save_failures(board)


def test_two_large_saves_in_flight_together_both_arrive_without_a_failed_attempt(browser, client):
    """**המכסה משותפת.** שני פתקים, שכל אחד מהם נכנס לבדו במכסה ושניהם יחד לא, נשמרים בזמן שהראשון עדיין באוויר.
    השני יוצא כבקשה רגילה — ולא כ-keepalive שהדפדפן היה מפיל לפני שהוא יוצא, עם ``save note failed`` וניסיון חוזר."""
    client.db.sticky_notes.docs.append(_doc(N1, "ראשון"))
    client.db.sticky_notes.docs.append(_doc(N2, "שני", position_x=440))
    lp = LivePage(browser, client, BOARD_MANAGER, viewport=(1280, 800))
    lp.wait_note(N1)
    lp.wait_note(N2)
    big = "א" * 24_000  # 64,000 תווי base64: לבד — מתחת למכסה; שניים — מעליה
    lp.hold_saves = True
    _paste(lp, N1, big)
    lp.page.locator(lp.sel(N1, ".sticky-note-content")).blur()
    _wait_until(lp, lambda: len(lp.held_saves) >= 1, what="השמירה של הראשון יצאה")
    _paste(lp, N2, big + "ב")
    lp.page.locator(lp.sel(N2, ".sticky-note-content")).blur()
    _wait_until(lp, lambda: len(lp.held_saves) >= 2, what="השמירה של השני יצאה בזמן שהראשון באוויר")
    lp.release_saves()
    lp.wait_saved(N1, big)
    lp.wait_saved(N2, big + "ב")
    assert not _save_failures(lp), _save_failures(lp)
    assert not lp.errors, lp.errors
    lp.close()


def test_closing_the_tab_while_a_large_save_is_in_flight_asks_first(board):
    """שמירה שאינה keepalive נקטעת עם העמוד, ולכן הדפדפן שואל לפני סגירה — כמו על עריכה שמחכה מאחורי שמירה.

    **במסלול של יציאה מעריכה** (``_flushFor`` ← ``_sendUpdate``), שמוציא את המטען מהתור לפני השליחה. במסלול
    המרוכז המטען נשאר בתור עד התשובה, ושם השאלה הייתה מופיעה גם בלי הבדיקה של השמירה שבאוויר — כלומר בדיקה עליו
    הייתה עוברת גם כשהבדיקה הזו חסרה (נמדד במוטציה)."""
    from sticky_notes_target import MAX_NOTE_CHARS

    board.hold_saves = True
    _paste(board, N1, "א" * MAX_NOTE_CHARS)
    board.page.locator(board.sel(N1, ".sticky-note-content")).blur()
    _wait_until(board, lambda: len(board.held_saves) >= 1, what="השמירה יצאה")
    assert board.held_saves[0].request.method == "PUT", "השמירה יצאה במסלול המרוכז ולא ביציאה מעריכה"
    assert board.page.evaluate("(id) => !window.__mgr._pending.has(id) && window.__mgr._inFlightWithoutKeepalive(id)", N1), \
        "המצב שהבדיקה מתיימרת לבדוק: אין מטען בתור, והשמירה שבאוויר אינה keepalive"
    assert _try_to_close(board) == ["beforeunload"]
    assert not board.page.is_closed(), "בחירה להישאר משאירה את העמוד"


def test_a_tablet_tab_closed_while_a_large_save_is_in_flight_keeps_the_text_and_offers_it_on_return(board):
    """**הטאבלט:** סגירת לשונית אינה מציגה את שאלת ``beforeunload``. השמירה באוויר בבקשה רגילה, הלשונית מוסתרת
    ונסגרת לפני שהיא נוחתת — והטקסט נשמר כטיוטה בדפדפן. בפתיחה מחדש הוא מוצע ברצועה, ו"שמור טיוטה" שומר אותו."""
    from sticky_notes_target import MAX_NOTE_CHARS

    text = "א" * MAX_NOTE_CHARS
    board.hold_saves = True
    _paste(board, N1, text)
    _wait_until(board, lambda: len(board.held_saves) >= 1, what="השמירה יצאה")
    _set_visibility(board, "hidden")
    drafts = _drafts_of(board, N1)
    assert drafts == [text], f"אין טיוטה של הטקסט שבדרך ({len(drafts)} טיוטות)"
    # השמירה שבאוויר לא תגיע: הלשונית נסגרת לפני שהשרת עונה, והשרת לא רואה אותה.
    board.hold_saves = False
    board.held_saves = []
    assert board.doc(N1)["content"] == "גרסה ישנה"
    board.reopen()
    board.wait_note(N1)
    bar = _wait_draft_bar(board, N1)
    assert bar["body"] == text, "הטקסט אינו מוצע מהטיוטה"
    assert board.textarea(N1) == "גרסה ישנה"
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, text, timeout_s=15.0)
    _wait_no_draft_bar(board, N1)
    assert board.textarea(N1) == text
    assert board.page.query_selector(board.sel(N1, ".sticky-note-remote")) is None, "התראה על הטקסט של המשתמש עצמו"


def _close_while_a_save_is_in_flight_and_let_it_land(lp, nid):
    """הלשונית מוסתרת ונסגרת בזמן שהשמירה של ``nid`` באוויר, **והשמירה נוחתת בשרת** — אבל התשובה לא מגיעה לדף שנסגר.
    כמו בטאבלט: סגירת לשונית בלי שאלה, ובקשה שממשיכה בלי העמוד. ואז הלשונית נפתחת מחדש."""
    _set_visibility(lp, "hidden")
    assert len(lp.held_saves) == 1, lp.held_saves
    lp._answer(lp.held_saves[0], deliver=False)  # השרת כותב; התשובה לא מגיעה
    lp.hold_saves = False
    lp.held_saves = []
    lp.reopen()
    lp.wait_note(nid)


def test_a_tablet_tab_closed_with_an_edit_behind_a_save_that_landed_offers_the_edit_without_calling_it_a_conflict(board):
    """עריכה שהוקלדה בזמן ששמירה הייתה באוויר נשמרת כטיוטה בסגירה. השמירה שבאוויר נחתה בשרת, ובפתיחה מחדש היא מזוהה
    **כשלנו** — כי הטיוטה זוכרת את השמירות שבאוויר. לכן הרצועה מציעה את העריכה בלי לומר שהפתק השתנה ממקום אחר, ואין
    "יש עדכון חדש" על הטקסט של המשתמש עצמו."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.hold_saves = True
    board.page.keyboard.type(" א")
    _wait_until(board, lambda: len(board.held_saves) >= 1, what="השמירה הראשונה יצאה")
    board.page.keyboard.type(" ב")
    board.page.wait_for_timeout(800)  # ה-debounce עבר, והמסלול המרוכז דילג על הפתק שבאוויר
    _close_while_a_save_is_in_flight_and_let_it_land(board, N1)
    assert board.doc(N1)["content"] == "גרסה ישנה א", "בקרת שפיות: השמירה שבאוויר נחתה"
    bar = _wait_draft_bar(board, N1)
    assert bar["body"] == "גרסה ישנה א ב", bar
    assert "השתנה בשרת" not in bar["status"], "שמירה של המשתמש עצמו הוצגה כשינוי ממקום אחר"
    assert board.textarea(N1) == "גרסה ישנה א"
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, "גרסה ישנה א ב")
    _wait_no_draft_bar(board, N1)
    assert board.textarea(N1) == "גרסה ישנה א ב"
    assert board.page.query_selector(board.sel(N1, ".sticky-note-remote")) is None, "התראה על הטקסט של המשתמש עצמו"


def test_a_tablet_tab_closed_after_reverting_the_text_behind_a_save_offers_the_revert(board):
    """המשתמש שינה, השמירה יצאה, והוא החזיר את הטקסט בדיוק למה שהיה — מה שבמסך שווה לבסיס, אבל מטען בתור. השמירה
    שבאוויר נוחתת והלשונית נסגרת: בפתיחה מחדש השרת מחזיק את השינוי, והרצועה מציעה לשמור את מה שהמשתמש השאיר."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.hold_saves = True
    board.page.keyboard.type(" א")
    _wait_until(board, lambda: len(board.held_saves) >= 1, what="השמירה הראשונה יצאה")
    board.page.keyboard.press("Backspace")
    board.page.keyboard.press("Backspace")
    assert board.textarea(N1) == "גרסה ישנה", "בקרת שפיות: הטקסט חזר בדיוק לבסיס"
    board.page.wait_for_timeout(800)
    _close_while_a_save_is_in_flight_and_let_it_land(board, N1)
    assert board.doc(N1)["content"] == "גרסה ישנה א", "בקרת שפיות: השמירה שבאוויר נחתה"
    bar = _wait_draft_bar(board, N1)
    assert bar["body"] == "גרסה ישנה" and "השתנה בשרת" not in bar["status"], bar
    assert board.textarea(N1) == "גרסה ישנה א"
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, "גרסה ישנה")
    _wait_no_draft_bar(board, N1)
    assert board.textarea(N1) == "גרסה ישנה"
    assert board.page.query_selector(board.sel(N1, ".sticky-note-remote")) is None


def _drafts_of(lp, nid):
    """הטקסט שבכל טיוטה של ``nid`` שנשמרה בדפדפן — מה שהטעינה הבאה תמצא."""
    return lp.page.evaluate(
        "(id) => { const out = []; for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i);"
        " if (k.startsWith('sticky-notes:held-draft:' + id)) out.push(JSON.parse(localStorage.getItem(k)).local.content); }"
        " return out; }", nid)


def _failed_saves(lp):
    return sum(1 for _method, _path, status in lp.answers if status == 503)


#: **מסתיר את הלשונית ברגע שהמצב מוכן, באותה משימה של הדפדפן**: אין טיוטה שמחכה להחלטה, אין שמירה באוויר, ויש מטען
#: בתור — ואז ``visibilitychange``, בלי שום ``await`` ביניהם. בדיקה ואחריה הסתרה בשתי קריאות נפרדות השאירו חלון שבו
#: טיימר השמירה (ה-debounce או הניסיון החוזר ברקע) שלח ``POST /batch``, והפתק היה נשאר בתור. מחזיר ``true`` רק כשהסתיר.
HIDE_WHEN_QUEUED_JS = """(id) => {
    const m = window.__mgr; const e = m && m.notes.get(id);
    if (!e || e.heldDraft || m._inFlight.has(id) || !m._pending.has(id)) return false;
    Object.defineProperty(document, 'visibilityState', { get: () => 'hidden', configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
    return true; }"""


#: **טיימרי השמירה של העמוד נעצרים** — ה-debounce והניסיון החוזר ברקע — כמו בלשונית שנסגרת, שאינה מגיעה אליהם. מטען
#: שחוזר לתור אחרי כשל נשאר בו עד ההסתרה, ויוצא רק בה (``_flushPendingKeepalive``). ההסתרה
#: עצמה אינה משתנה: ``flush`` של debounce שאין לו טיימר מחזיר ``undefined`` גם בקוד האמיתי, ואז ``_flushDebounceTimer``
#: שולח את מה שנשאר בתור. בלי העצירה, ה-debounce (``AUTO_SAVE_DEBOUNCE_MS``) יכול לשלוח ``POST /batch`` לפני שהבדיקה
#: מתחילה לחכות למצב — והיא נכשלת בתום הזמן, לפי מהירות המכונה. מסמן את העמוד (``__saveTimersFrozen``).
FREEZE_SAVE_TIMERS_JS = """() => { const m = window.__mgr;
    m._saveDebounced.cancel();
    m._saveDebounced = Object.assign(() => {}, { cancel() {}, flush() {} });
    if (m._autoFlushTimer) { clearInterval(m._autoFlushTimer); m._autoFlushTimer = null; }
    m._ensureBackgroundAutoFlush = () => {};
    window.__saveTimersFrozen = true; }"""


def _freeze_save_timers(lp):
    lp.page.evaluate(FREEZE_SAVE_TIMERS_JS)


def _hidden_with_the_text_leaving_in_keepalive(lp, nid):
    """הלשונית מוסתרת, והשמירה שיוצאת בהסתרה נעצרת לפני השרת. **המצב שהבדיקות כאן בודקות**: אין מטען בתור, והשמירה
    שבאוויר היא ``PUT`` עם ``keepalive`` — הטקסט "בדרך". שמירה מרוכזת שהייתה יוצאת במקום (הניסיון החוזר ברקע) הייתה
    משאירה את הפתק בתור, ואז טיוטה נכתבת ממילא, והבדיקה הייתה עוברת בלי קשר לתיקון.

    **הקורא עוצר את טיימרי השמירה לפני שהמטען נכנס לתור** (``_freeze_save_timers``) — לפני הכשל שמחזיר אותו לתור.
    עצירה כאן הייתה מאוחרת מדי: הטיימר כבר דרוך, ואולי כבר שלח."""
    assert lp.page.evaluate("() => window.__saveTimersFrozen === true"), "טיימרי השמירה לא נעצרו לפני שהמטען נכנס לתור"
    lp.hold_saves = True
    lp.page.wait_for_function(HIDE_WHEN_QUEUED_JS, arg=nid, timeout=8000)
    # השמירה נולדת בהסתרה עצמה, ו-``fetch`` מגיע ל-``page.route`` רק אחרי שהאירוע כבר טופל.
    _wait_until(lp, lambda: len(lp.held_saves) >= 1, what="השמירה של ההסתרה יצאה")
    lp.page.wait_for_timeout(300)
    assert len(lp.held_saves) == 1, lp.held_saves
    assert lp.held_saves[0].request.method == "PUT", "השמירה יצאה במסלול המרוכז ולא בהסתרה"
    assert lp.page.evaluate(
        "(id) => { const r = window.__mgr._inFlight.get(id);"
        " return !window.__mgr._pending.has(id) && !!r && !!r.flight && r.flight.keepalive === true; }", nid), \
        "המצב שהבדיקה מתיימרת לבדוק: אין מטען בתור, והשמירה שבאוויר היא keepalive"


def test_a_tablet_tab_closed_again_after_failed_saves_comes_back_with_the_newest_text_and_no_notice(board):
    """**טיוטה מהסתרה קודמת מתעדכנת גם כשהטקסט יוצא ב-keepalive.** הסתרה ראשונה כותבת טיוטה (עריכה מאחורי שמירה
    שבאוויר). הלשונית חוזרת, השמירות נכשלות, והמשתמש ממשיך להקליד. בהסתרה השנייה הרשת חזרה: הטקסט יוצא ב-keepalive,
    נוחת בשרת, והלשונית נסגרת לפני שהתשובה מגיעה. עד התיקון נשארה הטיוטה של ההסתרה הראשונה, ובפתיחה מחדש הוצג
    הטקסט הישן עם "יש עדכון חדש" על הטקסט החדש של המשתמש עצמו — ו"התעלם" היה שומר את הישן מעליו."""
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.hold_saves = True
    board.page.keyboard.type(" א")
    _wait_until(board, lambda: len(board.held_saves) >= 1, what="השמירה הראשונה יצאה")
    board.page.keyboard.type(" ב")
    board.page.wait_for_timeout(800)  # ה-debounce עבר, והמסלול המרוכז דילג על הפתק שבאוויר
    _set_visibility(board, "hidden")
    assert _drafts_of(board, N1) == ["גרסה ישנה א ב"], "בקרת שפיות: ההסתרה הראשונה כתבה טיוטה"
    _set_visibility(board, "visible")
    # אין רשת: השמירה שבאוויר נכשלת, וכך גם כל שמירה בזמן שהלשונית פתוחה — שום אישור לא מעדכן את הטיוטה.
    board.fail_saves = 50
    board.hold_saves = False
    held, board.held_saves = board.held_saves, []
    held[0].fulfill(status=503, content_type="application/json", body='{"ok": false}')
    in_flight = "(id) => window.__mgr._inFlight.has(id)"
    _wait_until(board, lambda: not board.page.evaluate(in_flight, N1), what="הניסיון אחרי הכשל נגמר")
    failed = _failed_saves(board)
    board.page.keyboard.type(" ג")
    _wait_until(board, lambda: _failed_saves(board) > failed and not board.page.evaluate(in_flight, N1),
                what="גם השמירה של מה שהוקלד אחר כך נכשלה")
    # עוד לפני שהרשת חוזרת: ניסיון שיוצא מעכשיו נכשל, והמטען חוזר לתור ונשאר בו — עד ההסתרה.
    _freeze_save_timers(board)
    _wait_until(board, lambda: not board.page.evaluate(in_flight, N1), what="ניסיון שיצא לפני העצירה נגמר")
    board.fail_saves = 0
    _hidden_with_the_text_leaving_in_keepalive(board, N1)
    board._answer(board.held_saves[0], deliver=False)  # השרת כותב; התשובה לא מגיעה לדף שנסגר
    board.hold_saves = False
    board.held_saves = []
    board.reopen()
    board.wait_note(N1)
    assert board.doc(N1)["content"] == "גרסה ישנה א ב ג", "בקרת שפיות: השמירה שיצאה בהסתרה נחתה"
    _wait_until(board, lambda: board.textarea(N1) == "גרסה ישנה א ב ג", what="הטקסט החדש במסך")
    board.page.wait_for_timeout(800)
    assert board.page.query_selector(board.sel(N1, ".sticky-note-remote")) is None, "התראה על הטקסט של המשתמש עצמו"
    assert board.textarea(N1) == "גרסה ישנה א ב ג"


def test_a_tablet_tab_closed_offline_keeps_the_text_of_a_short_note_and_offers_it_on_return(board):
    """**בלי רשת, גם טקסט שיוצא ב-keepalive נשמר כטיוטה.** השמירות נכשלות, והלשונית מוסתרת ונסגרת. השמירה שיוצאת
    בהסתרה היא keepalive (הגוף קטן), אבל היא לא מגיעה לשרת. עד נובמבר 2026 לא נכתבה טיוטה, כי הטקסט נחשב "בדרך" — והוא
    אבד. בפתיחה מחדש הוא מוצע ברצועה, ו"שמור טיוטה" שומר אותו."""
    board.fail_saves = 50
    board.page.click(board.sel(N1, ".sticky-note-content"))
    board.page.wait_for_timeout(400)
    board.page.keyboard.press("End")
    board.page.keyboard.type(" בלי רשת")
    in_flight = "(id) => window.__mgr._inFlight.has(id)"
    _wait_until(board, lambda: _failed_saves(board) > 0 and not board.page.evaluate(in_flight, N1),
                what="השמירה נכשלה")
    # עוד לפני שהרשת חוזרת: ניסיון שיוצא מעכשיו נכשל, והמטען חוזר לתור ונשאר בו — עד ההסתרה.
    _freeze_save_timers(board)
    _wait_until(board, lambda: not board.page.evaluate(in_flight, N1), what="ניסיון שיצא לפני העצירה נגמר")
    board.fail_saves = 0
    _hidden_with_the_text_leaving_in_keepalive(board, N1)
    assert _drafts_of(board, N1) == ["גרסה ישנה בלי רשת"], "אין טיוטה של טקסט ששמירתו נכשלה"
    # השמירה שבאוויר לא מגיעה: אין רשת, והלשונית נסגרת.
    board.hold_saves = False
    board.held_saves = []
    assert board.doc(N1)["content"] == "גרסה ישנה"
    board.reopen()
    board.wait_note(N1)
    bar = _wait_draft_bar(board, N1)
    assert bar["body"] == "גרסה ישנה בלי רשת", bar
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, "גרסה ישנה בלי רשת", timeout_s=15.0)
    _wait_no_draft_bar(board, N1)
    assert board.textarea(N1) == "גרסה ישנה בלי רשת"
    assert board.page.query_selector(board.sel(N1, ".sticky-note-remote")) is None


def test_a_draft_stays_when_the_tab_closes_before_its_save_reaches_the_server(board):
    """**הטיוטה יוצאת מהאחסון רק כשקריאה של השרת מראה שהוא מחזיק אותה.** "שמור טיוטה" נלחץ, והלשונית נסגרת לפני שהבקשה
    מגיעה לשרת: הטיוטה נשארת כמו שהיא, והטעינה הבאה מציעה אותה שוב."""
    restored = "גרסה ישנה + מהטיוטה"
    _seed_draft(board, N1, restored, key="earlier-tab")
    board.reopen()
    board.wait_note(N1)
    _wait_draft_bar(board, N1)
    stored = board.page.evaluate(STORED_DRAFTS_JS, N1)
    board.hold_saves = True
    board.page.click(board.sel(N1, DRAFT_SAVE))
    _wait_until(board, lambda: len(board.held_saves) >= 1, what="השמירה של הטיוטה יצאה")
    bar = _draft_bar(board, N1)
    assert bar["saveOff"] is True and bar["discardOff"] is True and "שומר" in bar["status"], bar
    assert board.page.evaluate(STORED_DRAFTS_JS, N1) == stored, "הטיוטה השתנתה או נמחקה לפני שהשמירה שלה אומתה"
    # השמירה לא מגיעה לשרת: הלשונית נסגרת לפני כן.
    board.hold_saves = False
    board.held_saves = []
    assert board.doc(N1)["content"] == "גרסה ישנה"
    board.reopen()
    board.wait_note(N1)
    bar = _wait_draft_bar(board, N1)
    assert bar["body"] == restored, bar
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, restored, timeout_s=15.0)
    _wait_no_draft_bar(board, N1)
    assert board.textarea(N1) == restored
    assert _drafts_of(board, N1) == [], "השרת מחזיק את הטיוטה — היא יוצאת"


# ---------------------------------------------------------------------------
# דצמבר 2026: טיוטה שנמצאה באחסון מחכה להחלטה, ואינה נשמרת לבד
# ---------------------------------------------------------------------------
#
# ב-3.12.2026 שישה פתקים קיבלו גוף של פתקים אחרים: טקסט זר הגיע לתיבות בלי ``input``, נכתב כטיוטה כשהלשונית הוסתרה,
# והטעינה הבאה שמרה אותו בלי לשאול. הבדיקות כאן בודקות **מה הגיע לשרת** (``lp.sent`` והמסמך שבדמה), ולא רק מה בתיבה.

#: נקודה על כותרת הפתק שגרירה מתחילה ממנה — לא כפתור, ולא שדה שם בעריכה (``_isDragExempt``).
DRAG_POINT_JS = """(sel) => { const h = document.querySelector(sel); const r = h.getBoundingClientRect();
  const y = r.top + r.height / 2;
  for (let x = r.left + 4; x < r.right - 4; x += 4) { const t = document.elementFromPoint(x, y);
    if (!t || !h.contains(t) || t.closest('.sticky-note-btn')) continue;
    const title = t.closest('.sticky-note-title');
    if (title && !title.hasAttribute('readonly')) continue;
    return { x, y }; }
  return null; }"""


def _drag_note(lp, nid, dx, dy):
    """גרירה אמיתית של הפתק בעכבר, מהכותרת."""
    at = lp.page.evaluate(DRAG_POINT_JS, lp.sel(nid, ".sticky-note-header"))
    assert at, "אין בכותרת נקודה שגרירה מתחילה ממנה"
    lp.page.mouse.move(at["x"], at["y"])
    lp.page.mouse.down()
    lp.page.mouse.move(at["x"] + dx / 2, at["y"] + dy / 2, steps=4)
    lp.page.mouse.move(at["x"] + dx, at["y"] + dy, steps=4)
    lp.page.mouse.up()


@pytest.mark.parametrize("foreign", ["גוף של פתק אחר", ""])
def test_save_draft_sends_the_draft_that_was_shown_and_never_what_the_textarea_holds(board, foreign):
    """**המוטציה שהמשתמש דרש.** מוצגת טיוטה עם גוף א'; מה שבתיבה מוחלף בשקט — בלי ``input``, כמו ערך שהדפדפן מציב
    בשחזור טפסים — לגוף אחר או לריק; ואז "שמור טיוטה". לשרת מגיע רק א'. עד דצמבר 2026 השחזור שלח את מה שהיה בתיבה ברגע
    השליחה."""
    draft = "גוף א — הטיוטה שהוצגה"
    _seed_draft(board, N1, draft)
    board.reopen()
    board.wait_note(N1)
    assert _wait_draft_bar(board, N1)["body"] == draft
    board.page.eval_on_selector(board.sel(N1, ".sticky-note-content"), "(t, v) => { t.value = v; }", foreign)
    assert board.textarea(N1) == foreign, "בקרת שפיות: מה שבתיבה הוחלף"
    sent = len(board.sent)
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, draft)
    _wait_no_draft_bar(board, N1)
    board.page.wait_for_timeout(4500)  # ה-debounce וסבב של השמירה הכפויה — שמירה של מה שבתיבה הייתה יוצאת כאן
    assert _sent_texts(board, N1, sent) == [draft], _sent_to(board, N1, sent)
    assert board.doc(N1)["content"] == draft
    assert board.textarea(N1) == draft, "התיבה אינה מציגה את מה שהשרת מחזיק"


def test_saving_a_draft_of_the_name_sends_the_name_that_was_shown(browser, client):
    """אותו כלל לשם הפתק: נשלח השם שבטיוטה שהוצגה, ולא מה שבשדה השם ברגע הלחיצה."""
    client.db.sticky_notes.docs.append(_doc(N1, "גוף", title="שם ישן"))
    lp = LivePage(browser, client, BOARD_MANAGER)
    lp.wait_note(N1)
    _seed_draft(lp, N1, "גוף", title="שם מהטיוטה")
    lp.reopen()
    lp.wait_note(N1)
    bar = _wait_draft_bar(lp, N1)
    assert bar["title"] == "שם: שם מהטיוטה" and bar["body"] is None, bar
    lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-title"), "t => { t.value = 'שם זר'; }")
    sent = len(lp.sent)
    lp.page.click(lp.sel(N1, DRAFT_SAVE))
    _wait_until(lp, lambda: lp.doc(N1).get("title") == "שם מהטיוטה", what="השם שבטיוטה נשמר")
    _wait_no_draft_bar(lp, N1)
    sent_now = _sent_to(lp, N1, sent)
    assert [s.get("title") for s in sent_now] == ["שם מהטיוטה"] and "content" not in sent_now[0], sent_now
    assert lp.doc(N1)["content"] == "גוף"
    assert lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-title"), "t => t.value") == "שם מהטיוטה"
    assert not lp.errors, lp.errors
    lp.close()


def test_reloading_the_board_sends_no_draft_and_no_note_gets_the_body_of_another(browser, client):
    """**מה שקרה ב-3.12.2026, מהצד של השרת.** שלושה פתקים, ולכל אחד טיוטה שמחזיקה גוף של פתק אחר — אחת מהן ריקה — עם
    האסימון הנוכחי של הפתק, כך שהשרת היה מקבל אותה כשמירה חוקית. טעינת הלוח אינה שולחת כלום: אף פתק אינו מקבל גוף של
    אחר, וריק אינו מחליף תוכן. כל טיוטה מוצגת בפתק שלה, לפי המזהה שלו, והתיבות מציגות את מה שהשרת מחזיק."""
    bodies = {N1: "הגוף של הראשון", N2: "הגוף של השני", N3: "הגוף של השלישי"}
    for i, (nid, body) in enumerate(bodies.items()):
        client.db.sticky_notes.docs.append(_doc(nid, body, position_x=20 + 380 * i))
    lp = LivePage(browser, client, BOARD_MANAGER, viewport=(1280, 800))
    for nid in bodies:
        lp.wait_note(nid)
    # הערבוב: כל פתק מקבל כטיוטה את הגוף של הפתק שלפניו, והראשון — ריק.
    mixed = {N1: "", N2: bodies[N1], N3: bodies[N2]}
    for nid, text in mixed.items():
        _seed_draft(lp, nid, text)
    stored = {nid: lp.page.evaluate(STORED_DRAFTS_JS, nid) for nid in bodies}
    sent = len(lp.sent)
    lp.reopen()
    for nid in bodies:
        lp.wait_note(nid)
    lp.page.wait_for_timeout(4500)  # ה-debounce, וגם סבב של השמירה הכפויה ברקע (3.5 שניות)
    # קודם מה שהגיע לשרת — זה הבאג; הרצועות נבדקות אחריו.
    assert not lp.sent[sent:], f"טעינת הלוח שלחה טיוטות בלי החלטה: {lp.sent[sent:]}"
    for nid, body in bodies.items():
        assert lp.doc(nid)["content"] == body, f"פתק {nid[0]} נכתב: {lp.doc(nid)['content']!r}"
    bars = {nid: _wait_draft_bar(lp, nid) for nid in bodies}
    for nid, body in bodies.items():
        assert lp.textarea(nid) == body, "התיבה אינה מציגה את מה שהשרת מחזיק"
        assert lp.page.evaluate(STORED_DRAFTS_JS, nid) == stored[nid], "טיוטה שמחכה השתנתה או נמחקה בלי החלטה"
    # כל טיוטה בפתק שלה — לפי המזהה, לא לפי המקום בעמוד: הפתקים שטיוטה מחכה בהם נשארים במקומם מהציור מהקאש.
    assert bars[N2]["body"] == bodies[N1] and bars[N3]["body"] == bodies[N2], bars
    assert bars[N1]["body"] == "הטיוטה ריקה" and "שמירת הטיוטה הריקה תמחק את תוכן הפתק." in bars[N1]["status"], bars[N1]
    # ויתור על שתיים, ומחיקה מכוונת של תוכן באחת — רק מה שנבחר מגיע לשרת.
    lp.page.click(lp.sel(N2, DRAFT_DISCARD))
    lp.page.click(lp.sel(N3, DRAFT_DISCARD))
    lp.page.click(lp.sel(N1, DRAFT_SAVE))
    lp.wait_saved(N1, "")
    for nid in bodies:
        _wait_no_draft_bar(lp, nid)
    lp.page.wait_for_timeout(1000)
    after = lp.sent[sent:]
    assert len(after) == 1 and list(after[0]) == [N1] and after[0][N1].get("content") == "", after
    assert lp.doc(N2)["content"] == bodies[N2] and lp.doc(N3)["content"] == bodies[N3]
    assert all(lp.page.evaluate(DRAFT_KEYS_JS, nid) == [] for nid in bodies)
    assert not lp.errors, lp.errors
    lp.close()


def test_a_note_with_a_waiting_draft_sends_nothing_while_other_notes_are_saved_as_usual(browser, client):
    """**העצירה נאכפת גם ברגע האחרון.** לפתק שטיוטה מחכה בו יש מטען בתור — הזזה אמיתית, וגם טקסט שהגיע לתור שלא דרך
    הקלדה — וטיימר השמירה כבר רץ. הבקשה המרוכזת יוצאת בלי הפתק הזה, והפתק השני שבה נשמר כרגיל. גם הסתרת הלשונית,
    ``pagehide`` ושליחה ישירה של הפתק אינם שולחים ממנו כלום, ואינם משחררים אותו. אחרי ההחלטה ההזזה יוצאת — והטקסט שהגיע
    לתור לא."""
    client.db.sticky_notes.docs.append(_doc(N1, "ראשון"))
    client.db.sticky_notes.docs.append(_doc(N2, "שני", position_x=460))
    lp = LivePage(browser, client, BOARD_MANAGER, viewport=(1280, 800))
    lp.wait_note(N1)
    lp.wait_note(N2)
    _seed_draft(lp, N1, "טיוטה של הראשון")
    lp.reopen()
    lp.wait_note(N1)
    lp.wait_note(N2)
    _wait_draft_bar(lp, N1)
    stored = lp.page.evaluate(STORED_DRAFTS_JS, N1)
    sent = len(lp.sent)
    pending = "(id) => window.__mgr._pending.get(id) || null"
    _drag_note(lp, N1, 0, 90)
    assert (lp.page.evaluate(pending, N1) or {}).get("position"), "בקרת שפיות: ההזזה בתור"
    # טקסט שמגיע למשפך השמירה בפתק שממתין — אינו נכנס לתור.
    lp.page.evaluate("(sel) => window.__mgr._queueSave(document.querySelector(sel), { content: 'טקסט זר' })", lp.sel(N1))
    assert "content" not in lp.page.evaluate(pending, N1), "טקסט נכנס לתור של פתק שטיוטה מחכה בו"
    # וגם כשהוא כבר בתור, עם טיימר דרוך — כמו מטען שנכנס לפני שהפתק נעצר — הוא אינו יוצא.
    lp.page.evaluate("""(id) => { const m = window.__mgr;
        m._pending.set(id, Object.assign({}, m._pending.get(id) || {}, { content: 'טקסט זר' })); m._saveDebounced(); }""", N1)
    assert lp.page.evaluate(pending, N1).get("content") == "טקסט זר", "בקרת שפיות: הטקסט הזר בתור"
    lp.page.click(lp.sel(N2, ".sticky-note-content"))
    lp.page.wait_for_timeout(300)
    lp.page.keyboard.press("End")
    lp.page.keyboard.type(" — שלי")
    lp.wait_saved(N2, "שני — שלי")
    lp.page.wait_for_timeout(4500)  # גם סבב של השמירה הכפויה ברקע
    assert _sent_texts(lp, N2, sent) and not _sent_to(lp, N1, sent), f"פתק שטיוטה מחכה בו נשלח: {lp.sent[sent:]}"
    _set_visibility(lp, "hidden")
    lp.page.evaluate("() => window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: false }))")
    lp.page.evaluate("(id) => { window.__mgr._sendUpdate(id, { content: 'טקסט זר' }, 0); }", N1)
    lp.page.wait_for_timeout(800)
    _set_visibility(lp, "visible")
    assert not _sent_to(lp, N1, sent), f"פתק שטיוטה מחכה בו נשלח: {_sent_to(lp, N1, sent)}"
    assert lp.doc(N1)["content"] == "ראשון" and lp.doc(N1)["position_y"] == 40
    assert lp.page.evaluate(STORED_DRAFTS_JS, N1) == stored, "ההסתרה כתבה מעל הטיוטה שמחכה"
    bar = _draft_bar(lp, N1)
    assert bar and bar["saveOff"] is False and bar["body"] == "טיוטה של הראשון", f"העצירה שוחררה בלי החלטה: {bar}"
    # ההחלטה משחררת את הפתק: ההזזה שחיכתה יוצאת, והטקסט שהגיע לתור לא.
    lp.page.click(lp.sel(N1, DRAFT_DISCARD))
    _wait_until(lp, lambda: lp.doc(N1)["position_y"] != 40, what="ההזזה נשמרה אחרי ההחלטה")
    lp.page.wait_for_timeout(1500)
    assert not _sent_texts(lp, N1, sent), f"טקסט שלא הוקלד נשלח אחרי ההחלטה: {_sent_to(lp, N1, sent)}"
    assert lp.doc(N1)["content"] == "ראשון"
    assert not lp.errors, lp.errors
    lp.close()


def test_hiding_closing_and_switching_away_keep_the_waiting_draft_as_it_is(board):
    """**הסתרה, סגירה וניווט אינם מחליפים את הטיוטה שמחכה במה שבתיבה.** טקסט זר מגיע לתיבה בלי ``input`` בזמן שהטיוטה
    מחכה; הלשונית מוסתרת, המנהל מתפרק (מעבר קובץ), והלשונית נסגרת ונפתחת. אחרי כל אחד מהם הטיוטה שבאחסון היא אותה
    מחרוזת, אין טיוטה חדשה, דבר לא נשלח, והרצועה עדיין מציעה את אותה טיוטה."""
    _seed_draft(board, N1, "הטיוטה שמחכה")
    board.reopen()
    board.wait_note(N1)
    _wait_draft_bar(board, N1)
    stored = board.page.evaluate(STORED_DRAFTS_JS, N1)
    sent = len(board.sent)

    def foreign_text_reaches_the_textarea():
        board.page.eval_on_selector(board.sel(N1, ".sticky-note-content"), "t => { t.value = 'טקסט זר'; }")

    def nothing_changed(after):
        assert board.page.evaluate(STORED_DRAFTS_JS, N1) == stored, f"{after}: הטיוטה שמחכה הוחלפה, או נכתבה טיוטה חדשה"
        assert not board.sent[sent:], f"{after}: נשלחה שמירה — {board.sent[sent:]}"
        assert board.doc(N1)["content"] == "גרסה ישנה"

    foreign_text_reaches_the_textarea()
    _set_visibility(board, "hidden")
    board.page.wait_for_timeout(700)
    nothing_changed("הסתרה")
    _set_visibility(board, "visible")
    foreign_text_reaches_the_textarea()
    board.page.evaluate("async () => { await window.__mgr.destroy(); %s }" % BOARD_MANAGER)
    board.wait_note(N1)
    assert _wait_draft_bar(board, N1)["body"] == "הטיוטה שמחכה"
    nothing_changed("פירוק המנהל")
    foreign_text_reaches_the_textarea()
    _set_visibility(board, "hidden")
    board.reopen()
    board.wait_note(N1)
    assert _wait_draft_bar(board, N1)["body"] == "הטיוטה שמחכה"
    board.page.wait_for_timeout(4500)
    nothing_changed("סגירה ופתיחה")
    assert board.textarea(N1) == "גרסה ישנה"


def test_giving_up_a_draft_deletes_only_it_writes_nothing_and_returns_the_textarea_to_the_server_version(board):
    """**"ותר על הטיוטה".** נמחקת רק הטיוטה שהוצגה; דבר אינו נכתב לשרת; **והתיבה חוזרת למה שהשרת מחזיק** — גם כשטקסט זר
    הגיע אליה בלי ``input`` בזמן ההמתנה. בלי ההחזרה, ההסתרה הבאה הייתה כותבת טיוטה חדשה מהטקסט הזר, והרצועה הייתה חוזרת.
    טיוטה אחרת של אותו פתק נשארת באחסון, ומוצגת עכשיו."""
    older = _seed_draft(board, N1, "טיוטה ישנה יותר", key="older-tab", over={"ts": 1, "at": 1})
    newer = _seed_draft(board, N1, "הטיוטה שמוצגת", key="newer-tab")
    # ``ts`` קובע תוקף (שבוע), ולכן נשאר של עכשיו; הסדר לפי ``at``.
    board.page.evaluate("""(key) => { const d = JSON.parse(localStorage.getItem(key)); d.ts = Date.now(); d.at = d.ts - 5000;
        localStorage.setItem(key, JSON.stringify(d)); }""", older)
    board.reopen()
    board.wait_note(N1)
    assert _wait_draft_bar(board, N1)["body"] == "הטיוטה שמוצגת"
    board.page.eval_on_selector(board.sel(N1, ".sticky-note-content"), "t => { t.value = 'טקסט זר'; }")
    sent = len(board.sent)
    board.page.click(board.sel(N1, DRAFT_DISCARD))
    board.page.wait_for_function("(sel) => (document.querySelector(sel) || {}).textContent === 'טיוטה ישנה יותר'",
                                 arg=board.sel(N1, ".sticky-note-draft-body"), timeout=8000)
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == [older], "הוויתור מחק יותר מהטיוטה שהוצגה, או לא מחק אותה"
    assert newer not in board.page.evaluate(DRAFT_KEYS_JS, N1)
    board.page.eval_on_selector(board.sel(N1, ".sticky-note-content"), "t => { t.value = 'טקסט זר'; }")
    board.page.click(board.sel(N1, DRAFT_DISCARD))
    _wait_no_draft_bar(board, N1)
    assert board.textarea(N1) == "גרסה ישנה", "התיבה לא חזרה למה שהשרת מחזיק"
    assert board.page.eval_on_selector(board.sel(N1, ".sticky-note-content"), "t => t.readOnly") is False, "הפתק נשאר נעול"
    # ההסתרה הבאה: אין בתיבה שום דבר שהשרת אינו מחזיק, ולכן לא נכתבת טיוטה ולא נשלח כלום.
    _set_visibility(board, "hidden")
    board.page.wait_for_timeout(4500)
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == [], "אחרי הוויתור נכתבה טיוטה חדשה ממה שהיה בתיבה"
    assert not board.sent[sent:], f"ויתור על טיוטה כתב לשרת: {board.sent[sent:]}"
    assert board.doc(N1)["content"] == "גרסה ישנה"


def test_a_note_that_changed_on_the_server_after_the_draft_was_shown_is_not_overwritten_by_the_click(board):
    """**הפתק השתנה בשרת בין ההצגה ללחיצה.** "שמור טיוטה" נושא את האסימון של הגרסה שהוצגה, והשרת דוחה אותו (409).
    הלקוח אינו שולח שוב עם אסימון חדש: הגרסה החדשה מוצגת בפתק, הרצועה אומרת שהפתק השתנה, והטיוטה נשארת. רק לחיצה
    נוספת — אחרי שהמשתמש ראה את שתיהן — שומרת."""
    _seed_draft(board, N1, "הטיוטה שלי")
    board.reopen()
    board.wait_note(N1)
    bar = _wait_draft_bar(board, N1)
    assert "השתנה בשרת" not in bar["status"], bar
    stored = board.page.evaluate(STORED_DRAFTS_JS, N1)
    board.agent_writes(N1, "גרסה חדשה מהסוכן")
    sent, since = len(board.sent), len(board.answers)
    board.page.click(board.sel(N1, DRAFT_SAVE))
    bar = _wait_draft_status(board, N1, "ולכן הטיוטה לא נשמרה")
    assert bar["saveOff"] is False and bar["body"] == "הטיוטה שלי", bar
    board.page.wait_for_timeout(4500)  # שליחה חוזרת, אילו הייתה, הייתה יוצאת עד כאן
    assert [a[2] for a in board.answers[since:] if a[0] == "PUT"] == [409], board.answers[since:]
    assert _sent_texts(board, N1, sent) == ["הטיוטה שלי"], "הטיוטה נשלחה שוב בלי לחיצה"
    assert board.doc(N1)["content"] == "גרסה חדשה מהסוכן", "הטיוטה נכתבה מעל גרסה שהמשתמש לא ראה"
    assert board.textarea(N1) == "גרסה חדשה מהסוכן", "הגרסה החדשה אינה מוצגת בפתק"
    assert board.page.evaluate(STORED_DRAFTS_JS, N1) == stored, "הטיוטה לא נשארה"
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, "הטיוטה שלי")
    _wait_no_draft_bar(board, N1)
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == []


@pytest.mark.parametrize("failure, line", [("fail_saves", "השמירה נכשלה, והטיוטה נשארה"),
                                           ("reject_saves", "השרת דחה את הטיוטה, והיא נשארה")])
def test_a_save_that_failed_keeps_the_draft(board, failure, line):
    """שמירה שנכשלה (503) או נדחתה (400) אינה מוחקת את הטיוטה: הרצועה אומרת מה קרה, והטיוטה נשארת באחסון כמו שהיא."""
    _seed_draft(board, N1, "הטיוטה שלי")
    board.reopen()
    board.wait_note(N1)
    _wait_draft_bar(board, N1)
    stored = board.page.evaluate(STORED_DRAFTS_JS, N1)
    setattr(board, failure, 1)
    board.page.click(board.sel(N1, DRAFT_SAVE))
    bar = _wait_draft_status(board, N1, line)
    assert bar["saveOff"] is False and bar["discardOff"] is False, bar
    assert board.doc(N1)["content"] == "גרסה ישנה"
    assert board.page.evaluate(STORED_DRAFTS_JS, N1) == stored, "שמירה שנכשלה מחקה או שינתה את הטיוטה"
    assert board.textarea(N1) == "גרסה ישנה"
    board.reopen()
    board.wait_note(N1)
    assert _wait_draft_bar(board, N1)["body"] == "הטיוטה שלי", "הטיוטה אינה מוצעת שוב אחרי שמירה שנכשלה"
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, "הטיוטה שלי")


def test_a_save_whose_answer_was_lost_is_settled_by_reading_the_note(board):
    """השרת כתב את הטיוטה, והתשובה אבדה בדרך. ההכרעה היא לפי קריאה של הפתק ולא לפי התשובה: הקריאה מראה שהשרת מחזיק
    את הטיוטה, והיא יוצאת מהאחסון."""
    _seed_draft(board, N1, "הטיוטה שלי")
    board.reopen()
    board.wait_note(N1)
    _wait_draft_bar(board, N1)
    board.drop_save_responses = 1
    board.page.click(board.sel(N1, DRAFT_SAVE))
    _wait_no_draft_bar(board, N1)
    assert board.doc(N1)["content"] == "הטיוטה שלי"
    assert board.textarea(N1) == "הטיוטה שלי"
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == []
    # הכשל שהדף ראה נרשם בקונסול, ואינו שגיאת עמוד.
    assert any("saving the kept draft failed" in text for kind, text in board.console if kind == "warning"), board.console


def test_a_draft_that_was_saved_but_could_not_be_read_back_stays_and_says_so(board):
    """השמירה התקבלה, והקריאה שאחריה נכשלה: אין ראיה למה שהפתק מחזיק, ולכן הטיוטה נשארת והרצועה אומרת שעוד אין אישור.
    הדגימה הבאה היא הקריאה שמכריעה."""
    _seed_draft(board, N1, "הטיוטה שלי")
    board.reopen()
    board.wait_note(N1)
    _wait_draft_bar(board, N1)
    board.fail_note_get = 1
    board.page.click(board.sel(N1, DRAFT_SAVE))
    bar = _wait_draft_status(board, N1, "עוד לא התקבל אישור")
    assert board.doc(N1)["content"] == "הטיוטה שלי", "בקרת שפיות: השרת כתב"
    assert len(board.page.evaluate(DRAFT_KEYS_JS, N1)) == 1, "הטיוטה נמחקה בלי ראיה מקריאה של השרת"
    assert bar["discardOff"] is False, bar
    board.poll_now()
    _wait_no_draft_bar(board, N1)
    assert board.textarea(N1) == "הטיוטה שלי"
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == []


def test_two_tabs_showing_the_same_draft_save_it_once(board):
    """שתי לשוניות פתוחות מציגות את אותה טיוטה. ההחלטה נעשית באחת; בשנייה הטיוטה שהוצגה כבר אינה באחסון, ולכן הלחיצה
    שם אינה שולחת כלום — והפתק משתחרר."""
    _seed_draft(board, N1, "הטיוטה שלי")
    board.reopen()
    board.wait_note(N1)
    _wait_draft_bar(board, N1)
    tab_b = board.new_tab()
    tab_b.wait_for_selector(board.sel(N1))
    _wait_draft_bar(board, N1, page=tab_b)
    sent = len(board.sent)
    board.page.click(board.sel(N1, DRAFT_SAVE))
    board.wait_saved(N1, "הטיוטה שלי")
    _wait_no_draft_bar(board, N1)
    tab_b.click(board.sel(N1, DRAFT_SAVE))
    _wait_no_draft_bar(board, N1, page=tab_b)
    tab_b.wait_for_timeout(1200)
    assert _sent_texts(board, N1, sent) == ["הטיוטה שלי"], f"הטיוטה נשמרה יותר מפעם אחת: {board.sent[sent:]}"
    # הלשונית השנייה מציגה את מה שהשרת מחזיק אחרי הדגימה, ולא טקסט משלה.
    board.poll_now(tab_b)
    tab_b.wait_for_function("(sel) => document.querySelector(sel).value === 'הטיוטה שלי'",
                            arg=board.sel(N1, ".sticky-note-content"))
    tab_b.close()


def test_a_note_with_a_waiting_draft_cannot_be_edited_until_the_decision(browser, client):
    """**הפתק נעול כל עוד הטיוטה מחכה** — התוכן, השם, סימון משימה, כלי ה-MD וביטול. כל אחד מהם היה כותב לשרת, או לתיבה,
    דבר שההחלטה על הטיוטה הייתה מוחקת."""
    client.db.sticky_notes.docs.append(_doc(N1, "- [ ] משימה\nטקסט", title="שם"))
    lp = LivePage(browser, client, BOARD_MANAGER)
    lp.wait_note(N1)
    _seed_draft(lp, N1, "- [ ] משימה\nטקסט מהטיוטה")
    lp.reopen()
    lp.wait_note(N1)
    _wait_draft_bar(lp, N1)
    sent, since = len(lp.sent), len(lp.requests)
    assert lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-content"), "t => t.readOnly") is True
    # סימון משימה: התיבה חוזרת, ושום בקשה אינה יוצאת.
    lp.page.click(lp.sel(N1, 'input[type="checkbox"][data-task-index="0"]'))
    lp.page.wait_for_timeout(600)
    assert not [r for r in lp.requests[since:] if r[1].endswith("/task")], "סימון משימה נשלח מפתק שטיוטה מחכה בו"
    assert lp.page.eval_on_selector(lp.sel(N1, 'input[type="checkbox"][data-task-index="0"]'), "b => b.checked") is False
    # עריכת השם אינה נפתחת.
    lp.page.evaluate("(sel) => window.__mgr._setTitleEditing(document.querySelector(sel), true)", lp.sel(N1))
    assert lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-title"), "t => t.hasAttribute('readonly')") is True
    # כלי MD וביטול אינם כותבים לתיבה.
    assert lp.page.evaluate("""(sel) => { const m = window.__mgr; const el = document.querySelector(sel);
        const tool = m._mdTools().find((t) => t.id === 'link'); return m._applyMdTool(el, tool); }""", lp.sel(N1)) is False
    lp.page.evaluate("(sel) => window.__mgr._undoLastChange(document.querySelector(sel))", lp.sel(N1))
    lp.page.wait_for_timeout(1200)
    assert lp.textarea(N1) == "- [ ] משימה\nטקסט"
    assert not lp.sent[sent:], lp.sent[sent:]
    assert lp.doc(N1)["content"] == "- [ ] משימה\nטקסט" and lp.doc(N1)["title"] == "שם"
    # ואחרי ההחלטה — הפתק נערך כרגיל.
    lp.page.click(lp.sel(N1, DRAFT_DISCARD))
    _wait_no_draft_bar(lp, N1)
    lp.page.click(lp.sel(N1, 'input[type="checkbox"][data-task-index="0"]'))
    _wait_until(lp, lambda: lp.doc(N1)["content"].startswith("- [x]"), what="הסימון נשמר אחרי ההחלטה")
    assert not lp.errors, lp.errors
    lp.close()


def test_a_draft_the_server_already_holds_is_dropped_without_asking(board):
    """טיוטה שהשרת כבר מחזיק את מה שבה — אין על מה להחליט: שמירה שלה לא הייתה משנה כלום. היא יוצאת מהאחסון בלי רצועה,
    ובלי בקשה לשרת."""
    _seed_draft(board, N1, "גרסה ישנה")
    sent = len(board.sent)
    board.reopen()
    board.wait_note(N1)
    _wait_until(board, lambda: board.page.evaluate(DRAFT_KEYS_JS, N1) == [], what="הטיוטה יצאה מהאחסון")
    board.page.wait_for_timeout(600)
    assert board.page.query_selector(board.sel(N1, ".sticky-note-draft")) is None
    assert board.page.eval_on_selector(board.sel(N1, ".sticky-note-content"), "t => t.readOnly") is False
    assert not board.sent[sent:], board.sent[sent:]


def test_deleting_a_note_takes_the_draft_that_was_waiting_in_it(board):
    """מחיקת הפתק היא ויתור על הפתק כולו: אף טעינה לא תגיע עוד לטיוטה שלו, ולכן הטיוטה שהוצגה יוצאת איתו."""
    _seed_draft(board, N1, "הטיוטה שלי")
    board.reopen()
    board.wait_note(N1)
    _wait_draft_bar(board, N1)
    board.page.evaluate("(sel) => window.__mgr._deleteNoteEl(document.querySelector(sel))", board.sel(N1))
    board.page.wait_for_selector(board.sel(N1), state="detached", timeout=8000)
    assert not board.db.sticky_notes.docs, "בקרת שפיות: הפתק נמחק בשרת"
    assert board.page.evaluate(DRAFT_KEYS_JS, N1) == [], "טיוטה של פתק שנמחק נשארה באחסון"


def test_an_open_note_with_a_waiting_draft_stays_open_and_says_why(browser, client):
    """**פתק שנפתח מעל עמוד** (הארכיון, עמוד הקבצים) — אותה משפחה, אותו מנהל. טיוטה שנמצאה מוצגת ברצועה ואינה נשמרת;
    סגירה של הפתק נעצרת ואומרת למה; ואחרי ההחלטה הוא נסגר."""
    client.db.sticky_notes.docs.append(_doc(N1, "בארכיון", board_id=None, title="שם", archived_at=T0))
    lp = _overlay_page(browser, client, "archive")
    _seed_draft(lp, N1, "טיוטה לפתק שבארכיון")
    sent = len(lp.sent)
    lp.reopen()
    lp.page.evaluate(OPEN_JS, f"/api/sticky-notes/archive/{N1}")
    lp.wait_note(N1)
    bar = _wait_draft_bar(lp, N1)
    assert bar["body"] == "טיוטה לפתק שבארכיון" and lp.textarea(N1) == "בארכיון", bar
    lp.page.evaluate("() => window.__mgr.closeOverlayNote()")
    lp.page.wait_for_timeout(600)
    assert lp.page.query_selector(lp.sel(N1)) is not None, "הפתק נסגר עם טיוטה שמחכה להחלטה"
    assert lp.page.evaluate("window.__closed") == []
    assert any("טיוטה מקומית שמחכה להחלטה" in t for t in lp.page.evaluate("window.__toasts")), lp.page.evaluate("window.__toasts")
    lp.page.wait_for_timeout(4500)
    assert not lp.sent[sent:], f"טיוטה נשלחה בלי החלטה: {lp.sent[sent:]}"
    lp.page.click(lp.sel(N1, DRAFT_SAVE))
    lp.wait_saved(N1, "טיוטה לפתק שבארכיון")
    _wait_no_draft_bar(lp, N1)
    lp.page.evaluate("() => window.__mgr.closeOverlayNote()")
    lp.page.wait_for_selector(lp.sel(N1), state="detached", timeout=8000)
    assert lp.page.evaluate("window.__closed") == [N1]
    assert not lp.errors, lp.errors
    lp.close()


@pytest.mark.parametrize("paper", PAPERS)
@pytest.mark.parametrize("theme", [None, "high-contrast"])
def test_the_draft_bar_is_readable_and_its_buttons_stay_reachable_on_every_paper(browser, client, paper, theme):
    """הרצועה בפתק קטן, עם טיוטה ארוכה: ההודעה קריאה (ניגודיות 7:1 לפחות, בדגימת פיקסלים), שום דבר אינו גולש מרוחב
    הפתק, ושני הכפתורים — הדרך היחידה לצאת מהמצב — נמצאים בתוך הפתק ומקבלים לחיצה. הפתק חותך את מה שגולש ממנו
    (``overflow: hidden``), ולכן רצועה גבוהה ממנו הייתה מעלימה אותם."""
    client.db.sticky_notes.docs.append(_doc(N1, "גוף", color=paper, width=260, height=220))
    manager = BOARD_MANAGER.replace("window.__mgr", (
        f"document.documentElement.setAttribute('data-theme', '{theme}'); window.__mgr") if theme else "window.__mgr")
    lp = LivePage(browser, client, manager, viewport=(700, 600), context_opts={"device_scale_factor": 2})
    lp.wait_note(N1)
    _seed_draft(lp, N1, "\n".join(f"שורה {i} של טיוטה ארוכה מספיק כדי לגלול" for i in range(1, 31)))
    lp.reopen()
    lp.wait_note(N1)
    _wait_draft_bar(lp, N1)
    box_js = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"
    note = lp.page.eval_on_selector(lp.sel(N1), box_js)
    bar = lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-draft"), box_js)
    text = lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-draft-text"), box_js)
    btns = lp.page.eval_on_selector_all(lp.sel(N1, ".sticky-note-draft-btn"), f"bs => bs.map({box_js})")
    on_top = lp.page.eval_on_selector_all(lp.sel(N1, ".sticky-note-draft-btn"), """bs => bs.map((b) => {
        const r = b.getBoundingClientRect();
        return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b; })""")
    content = lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-content"), box_js)
    im = _pixels(lp.page)
    bg = _mode(im, (bar[0] + 2, bar[1] + 1, bar[0] + 5, bar[1] + 3), 2)
    # טקסט כהה על רקע בהיר — הפיקסל הכהה ביותר; בניגודיות הגבוהה (לבן על שחור) — הבהיר ביותר.
    span = [(x, y) for y in range(int(text[1] * 2), int(text[3] * 2)) for x in range(int(text[0] * 2), int(text[2] * 2))]
    ink = _darkest(im, text, 2) if sum(bg) > 380 else max((im.getpixel(pt) for pt in span), key=sum)
    lp.close()
    assert len(btns) == 2 and all(on_top), f"כפתור של הרצועה מכוסה או חתוך: {on_top}"
    for box in [bar] + btns:
        assert note[0] - 0.5 <= box[0] and box[2] <= note[2] + 0.5, (box, note)
        assert note[1] - 0.5 <= box[1] and box[3] <= note[3] + 0.5, (box, note)
    # הרצועה משאירה מקום לגוף הפתק, שמציג את מה שהשרת מחזיק: כדי להחליט צריך לראות את שניהם. בתקרה של 70% נשארו כאן 16px.
    assert content[3] - content[1] >= 24, f"לא נשאר מקום לגוף הפתק: {content}"
    assert _contrast(ink, bg) >= 7, (paper, theme, ink, bg)


@pytest.mark.parametrize("theme", [None, "high-contrast"])
def test_in_a_phone_sized_note_the_draft_bar_scrolls_inside_itself_and_is_not_cut_by_the_note(browser, client, theme):
    """פתק בגודל שנוצר בטלפון (200×160), עם טיוטה ארוכה. אין בו מקום לכול: הרצועה מקבלת את מה שנשאר אחרי הכותרת, ומה
    שאינו נכנס נגלל **בתוכה** — היא אינה נחתכת בקצה הפתק, ואחרי גלילה לסופה שני הכפתורים מקבלים לחיצה."""
    client.db.sticky_notes.docs.append(_doc(N1, "גוף", width=200, height=160))
    manager = BOARD_MANAGER.replace("window.__mgr", (
        f"document.documentElement.setAttribute('data-theme', '{theme}'); window.__mgr") if theme else "window.__mgr")
    lp = LivePage(browser, client, manager, viewport=(700, 600))
    lp.wait_note(N1)
    _seed_draft(lp, N1, "\n".join(f"שורה {i} של טיוטה ארוכה מספיק כדי לגלול" for i in range(1, 31)))
    lp.reopen()
    lp.wait_note(N1)
    _wait_draft_bar(lp, N1)
    box_js = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"
    note = lp.page.eval_on_selector(lp.sel(N1), box_js)
    bar = lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-draft"), box_js)
    assert note[1] <= bar[1] and bar[3] <= note[3] + 0.5, f"הרצועה נחתכת בקצה הפתק: {bar} מול {note}"
    on_top = lp.page.eval_on_selector(lp.sel(N1, ".sticky-note-draft"), """bar => { bar.scrollTop = bar.scrollHeight;
        return Array.from(bar.querySelectorAll('.sticky-note-draft-btn')).map((b) => { const r = b.getBoundingClientRect();
          return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b; }); }""")
    assert on_top == [True, True], f"אחרי גלילה לסוף הרצועה כפתור עדיין אינו מקבל לחיצה: {on_top}"
    assert not lp.errors, lp.errors
    lp.close()


# ---------- הדפדפן מחזיר ערכים לשדות — והם אינם הופכים לעריכה ----------
#
# **מה קרה.** ב-3.12.2026 פתקים בלוח קיבלו גוף של פתקים אחרים. כרומיום, בחזרה לעמוד דרך ההיסטוריה ובשחזור לשוניות, מחזיר
# לתיבות טקסט בלי ``name`` את הערכים שהיו בהן לפי הסדר שלהן במסמך, בלי אירוע ``input`` (``tests/test_form_restore_browser.py``
# מודד את זה בלי הקוד של הפתקים). סדר הפתקים בעמוד תלוי במצב: ``loadNotes`` משאיר במקומו פתק שנגעו בו; חלונית שרשור פתוחה
# מוסיפה תיבה ריקה; והקאש, שממנו העמוד מצויר לפני שהרשימה מגיעה, משותף ללשוניות ויכול להיכתב בסדר של לשונית אחרת. הקוד
# ראה בתיבה ששונה מהבסיס עריכה של המשתמש: הפתק לא נבנה מחדש מהשרת, בהסתרת הלשונית נכתבה ממנו טיוטה, והטעינה הבאה שמרה
# אותה.
#
# **התרחיש כאן הוא אחד שנותן בדיוק את מה שנראה באירוע** — פתק 1 מתרוקן, 2 מקבל את של 6, 3 את של 1, 4 את של 2, 5 את של 3
# ו-6 את של 4 — ולא בהכרח הרצף שקרה אז: שתי לשוניות על אותו לוח, בכל אחת פתק אחר בעריכה כשהרשימה מגיעה, ובאחת מהן
# חלונית שרשור פתוחה. על הקוד שלפני דצמבר 2026 הטעינה הבאה כתבה את הגופים האלה לשרת.

RESTORED = [str(i) * 24 for i in range(1, 7)]
RESTORED_BODY = {nid: f"גוף סינתטי של פתק {i}" for i, nid in enumerate(RESTORED, 1)}
NOTE_ORDER_JS = "() => Array.from(document.querySelectorAll('.sticky-note')).map((n) => n.dataset.noteId[0]).join('')"
#: מה שהמשתמש רואה בשדה — הערך של הדפדפן עצמו. ``field.value`` מהעמוד הוא מה ש**קוד של העמוד** קורא, והוא תמיד הערך
#: המוכר (``trackFieldValue`` ב-``sticky-notes.js``); כדי לראות מה באמת בשדה קוראים דרך התכונה של אב-הטיפוס.
SHOWN_JS = "(field) => Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value').get.call(field)"
NOTE_BODIES_JS = f"""() => Object.fromEntries(Array.from(document.querySelectorAll('.sticky-note')).map((n) =>
    [n.dataset.noteId, ({SHOWN_JS})(n.querySelector('.sticky-note-content'))]))"""
CACHE_ORDER_JS = """(board) => { const raw = localStorage.getItem('sticky-notes:board:' + board);
    return raw ? JSON.parse(raw).notes.map((n) => String(n.id)[0]).join('') : null; }"""
#: כל הטיוטות שבאחסון, לפי מזהה הפתק — **רשימה** לכל פתק. לפתק יכולה להיות יותר מטיוטה אחת (המפתח נושא גם מזהה של
#: הטיוטה, וכל לשונית שכתבה מוסיפה משלה), ומיפוי של גוף אחד לכל פתק היה מסתיר את כל השאר.
ALL_DRAFTS_JS = """() => { const out = {};
    for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i);
      if (!k.startsWith('sticky-notes:held-draft:')) continue;
      const id = k.split(':')[2];
      (out[id] = out[id] || []).push(JSON.parse(localStorage.getItem(k)).local.content); }
    return out; }"""
#: השדות של הפתק נבנים **בלי** ``name`` — כמו עד דצמבר 2026. כך כרומיום מחזיר להם ערכים לפי המיקום בעמוד, והבדיקה רואה
#: מה הקוד עושה כשפתק מקבל ערך של פתק אחר.
RESTORABLE_FIELDS_JS = """(() => { const set = Element.prototype.setAttribute;
    Element.prototype.setAttribute = function (name, value) {
      if (name === 'name' && (this.tagName === 'TEXTAREA' || this.tagName === 'INPUT')) return;
      return set.call(this, name, value); }; })()"""
#: מה ש-``_healFields`` רושם כשהוא מחזיר לשדה את הערך שהעמוד הציב בו.
SET_BACK = "neither the page nor an input event put there"


def _set_back_warnings(lp):
    return [text for kind, text in lp.console if SET_BACK in text]


def _wait_note_order(page, expected):
    page.wait_for_function(f"(e) => ({NOTE_ORDER_JS})() === e", arg=expected, timeout=8000)


def _load_with_a_note_in_edit(lp, page, nid):
    """הטעינה של ``page`` כשהרשימה מוחזקת: נכנסים לעריכה בפתק ``nid`` מהציור מהקאש, ורק אז הרשימה מגיעה — כך הפתק נשאר
    במקומו, ושאר הפתקים מצוירים אחריו."""
    page.wait_for_selector(lp.sel(nid, ".sticky-note-content"))
    page.click(lp.sel(nid, ".sticky-note-content"))
    page.wait_for_function("(id) => window.__mgr.notes.get(id) && window.__mgr.notes.get(id).editing === true", arg=nid)
    lp.release_list()


def _leave_and_come_back(lp, page):
    """ניווט לעמוד אחר וחזרה, כשהרשימה מוחזקת. Playwright מפעיל את כרומיום בלי bfcache, ולכן העמוד נבנה מחדש — והדפדפן
    מחזיר לשדות טופס את הערכים שהיו בהם."""
    page.route("**/away.html", lambda r: r.fulfill(status=200, content_type="text/html", body="<!doctype html><p>away</p>"))
    lp.hold_list = True
    page.goto("http://notes.test/away.html")
    page.go_back()
    page.wait_for_selector(lp.sel(RESTORED[0], ".sticky-note-content"))
    assert page.evaluate("() => performance.getEntriesByType('navigation')[0].type") == "back_forward"
    # ההחזרה של הדפדפן רצה אחרי סיום הפענוח, ו-``pageshow`` אחריה; ההמתנה מכסה את שניהם.
    page.wait_for_timeout(700)


def _two_tabs_like_the_incident(browser, client, restorable, with_draft=False):
    """שש פתקים, ושתי לשוניות על אותו לוח. ``x``: פתק 6 נשאר ראשון (612345), עם חלונית שרשור פתוחה. ``y``: פתק 2 ראשון
    (213456), והקאש נכתב בסדר שלה — אחרי שעדכון של סוכן לפתק 5 נקלט בדגימה שלה.

    ``with_draft`` — לפתק 6 נשארת טיוטה כש-``x`` נסגרת, בדרך טבעית: הקלדה שהשמירה שלה נכשלת (השרת עונה 503 עד
    שהלשונית עוזבת — ``lp.fail_saves``), והחזרת הטקסט. מה שבתיבה שווה לגוף של הפתק, והטיוטה נכתבת כי השמירה שנכשלה
    אולי נחתה."""
    for i, nid in enumerate(RESTORED):
        client.db.sticky_notes.docs.append(_doc(
            nid, RESTORED_BODY[nid], created_at=T0 + dt.timedelta(seconds=i),
            position_x=30 + 170 * (i % 3), position_y=30 + 300 * (i // 3), width=160, height=140))
    lp = LivePage(browser, client, BOARD_MANAGER, viewport=(1100, 900))
    for nid in RESTORED:
        lp.wait_note(nid)
    if restorable:
        lp.ctx.add_init_script(RESTORABLE_FIELDS_JS)
    lp.hold_list = True
    lp.reopen()
    x = lp.page
    _load_with_a_note_in_edit(lp, x, RESTORED[5])
    _wait_note_order(x, "612345")
    if with_draft:
        # הפתק עדיין בעריכה מהטעינה, ולכן מקלידים בו ישר — לפני שחלונית השרשור נפתחת ומכסה אותו.
        lp.fail_saves = 500
        x.keyboard.press("Control+End")
        x.keyboard.type("x")
        _wait_until(lp, lambda: lp.fail_saves < 500, what="השמירה של ההקלדה יצאה ונכשלה")
        x.keyboard.press("Backspace")
        x.wait_for_timeout(200)
        assert lp.textarea(RESTORED[5]) == RESTORED_BODY[RESTORED[5]], "בקרה: הטקסט הוחזר"
    x.evaluate("() => document.activeElement && document.activeElement.blur()")
    x.click(lp.sel(RESTORED[5], ".sticky-note-threads-btn"))
    x.wait_for_selector(lp.sel(RESTORED[5], ".sticky-thread-input"))
    lp.hold_list = True
    y = lp.new_tab()
    _load_with_a_note_in_edit(lp, y, RESTORED[1])
    _wait_note_order(y, "213456")
    y.evaluate("() => document.activeElement && document.activeElement.blur()")
    lp.agent_writes(RESTORED[4], RESTORED_BODY[RESTORED[4]] + " — אחרי עדכון של סוכן")
    lp.poll_now(page=y)
    assert y.evaluate(CACHE_ORDER_JS, BOARD) == "213456", "בקרה: הקאש נכתב בסדר של הלשונית השנייה"
    return lp, x


def _server_bodies(lp):
    return {nid: lp.doc(nid)["content"] for nid in RESTORED}


def _foreign(texts, expected):
    """מתוך ``{מזהה פתק: גוף}`` — רק מה שאינו הגוף של אותו פתק."""
    return {nid: body for nid, body in texts.items() if body != expected[nid]}


def _foreign_drafts(drafts, expected):
    """מתוך ``{מזהה פתק: [הגוף של כל טיוטה שלו]}`` (``ALL_DRAFTS_JS``) — רק הטיוטות שהגוף שלהן אינו הגוף של אותו פתק."""
    return {nid: bad for nid, bodies in drafts.items() if (bad := [body for body in bodies if body != expected[nid]])}


@pytest.mark.parametrize("with_draft", [False, True], ids=["בלי טיוטה", "עם טיוטה לפתק 6"])
@pytest.mark.parametrize("restorable", [False, True], ids=["השדות כמו שהקוד בונה אותם", "שדות בלי name"])
def test_coming_back_to_the_board_moves_no_text_between_notes(browser, client, restorable, with_draft):
    """**השחזור של האירוע, מקצה לקצה.** הלשונית עם חלונית השרשור חוזרת לעמוד; אחר כך היא מוסתרת, והלוח נטען שוב.

    * **השדות כמו שהקוד בונה אותם** — עם ``name`` לפי מזהה הפתק: הדפדפן מחזיר לכל שדה את הערך הישן **שלו**, והקוד מחזיר
      לשדה את מה שהעמוד הציב בו. אזהרה ב-console יש רק על פתק שהגוף שלו השתנה בין שתי הטעינות, ולא על שום פתק אחר.
    * **שדות בלי** ``name`` — כמו עד דצמבר 2026: הדפדפן מחזיר לפי המיקום, כל פתק מקבל גוף של פתק אחר, והקוד מחזיר לכל
      שדה את מה שהעמוד הציב בו — האזהרה ב-console היא הראיה שזה קרה.
    * **עם טיוטה לפתק 6** — כמו בבוקר של האירוע, כשפתק אחד נשלח מיד אחרי החזרה לעמוד. **בלי טיוטה** — כמו אחר הצהריים,
      כשכל השאר נשלחו בטעינה הבאה.

    **ההשוואה מתחילה ממה שהגיע לשרת**, כדי שעל קוד ישן הבדיקה תיכשל על מה שנכתב: שום שמירה אינה נושאת גוף של פתק אחר,
    והשרת מחזיק לכל פתק את הגוף שלו. אחר כך: שום טיוטה באחסון אינה מחזיקה גוף של פתק אחר, הטעינה הבאה אינה מציעה
    טיוטה, וכל תיבה מחזיקה את הגוף של הפתק שלה — לפני שהרשימה מגיעה ואחריה."""
    lp, x = _two_tabs_like_the_incident(browser, client, restorable, with_draft)
    expected = _server_bodies(lp)
    since = len(lp.sent)
    # מה שכל תיבה מחזיקה בלשונית רגע לפני שהיא עוזבת — מה שהדפדפן יחזיר לשדה עם אותו ``name``. שונה ממה שהעמוד יציב
    # רק בפתק שסוכן עדכן בינתיים (פתק 5), כל עוד הדגימה של הלשונית הזו לא קלטה את העדכון.
    stale = set(_foreign(x.evaluate(NOTE_BODIES_JS), expected))
    _leave_and_come_back(lp, x)
    lp.fail_saves = 0                     # השרת חזר (``with_draft``)
    order = x.evaluate(NOTE_ORDER_JS)
    before_list = x.evaluate(NOTE_BODIES_JS)
    warnings = _set_back_warnings(lp)
    lp.release_list()
    x.wait_for_timeout(1500)        # הרשימה, הפיוס, וההמתנה של השמירה האוטומטית
    after_list = x.evaluate(NOTE_BODIES_JS)
    _set_visibility(lp, "hidden")
    x.wait_for_timeout(300)
    drafts = x.evaluate(ALL_DRAFTS_JS)
    lp.reopen()
    lp.page.wait_for_selector(lp.sel(RESTORED[0], ".sticky-note-content"))
    lp.page.wait_for_timeout(1500)
    bars = lp.page.locator(".sticky-note-draft").count()
    sent = [{nid: fields["content"] for nid, fields in req.items() if "content" in fields} for req in lp.sent[since:]]
    errors = list(lp.errors)
    server = _server_bodies(lp)
    lp.close()
    assert order == "213456", "בקרה: העמוד צויר מהקאש, בסדר שונה מזה שהיה בלשונית"
    wrong = [bad for bad in (_foreign(req, expected) for req in sent) if bad]
    assert not wrong, f"שמירה נשאה גוף שאינו של הפתק: {wrong}"
    assert server == expected
    assert not _foreign_drafts(drafts, expected), \
        f"טיוטה באחסון מחזיקה גוף שאינו של הפתק: {_foreign_drafts(drafts, expected)}"
    assert bars == 0, "הטעינה הבאה מציעה טיוטה"
    assert before_list == expected, "אחרי החזרה לעמוד, לפני שהרשימה הגיעה"
    assert after_list == expected, "אחרי שהרשימה הגיעה"
    if restorable:
        assert warnings, "בקרה: הדפדפן לא החזיר ערכים לשדות — הבדיקה לא בדקה את מה שהתכוונה"
    else:
        # עם ``name`` הדפדפן מחזיר לכל שדה רק את הערך הישן שלו, ולכן הקוד מחזיר למקום רק שדה שהערך הישן שלו שונה ממה
        # שהעמוד הציב. אזהרה על פתק אחר פירושה שהדפדפן שם בו ערך שאינו שלו.
        warned = {nid for nid in RESTORED if any(nid in text for text in warnings)}
        assert warned == stale, f"הוחזרו שדות של {sorted(warned)}, והערך הישן היה שונה רק ב-{sorted(stale)}: {warnings}"
    assert not errors, errors


def test_typing_in_a_note_after_coming_back_saves_the_text_of_that_note(browser, client):
    """הקלדה היא עריכה אמיתית, והשמירה שולחת את כל מה שבתיבה — ולכן מה שבתיבה ברגע ההקלדה חייב להיות הגוף של הפתק. כאן
    השדות בלי ``name`` (``RESTORABLE_FIELDS_JS``), ולכן הדפדפן מחזיר להם ערכים לפי המיקום; הרשימה מהשרת עוד לא הגיעה,
    והמשתמש מקליד בפתק 1 — שהדפדפן רוקן. לשרת מגיע הגוף של פתק 1 עם מה שהוקלד, ושום פתק אחר אינו נשלח."""
    lp, x = _two_tabs_like_the_incident(browser, client, restorable=True)
    expected = _server_bodies(lp)
    since = len(lp.sent)
    _leave_and_come_back(lp, x)
    x.click(lp.sel(RESTORED[0], ".sticky-note-content"))
    x.keyboard.press("Control+End")
    x.keyboard.type("!")
    lp.release_list()
    lp.wait_saved(RESTORED[0], RESTORED_BODY[RESTORED[0]] + "!")
    x.wait_for_timeout(800)
    sent = {nid: fields["content"] for req in lp.sent[since:] for nid, fields in req.items() if "content" in fields}
    assert sent == {RESTORED[0]: RESTORED_BODY[RESTORED[0]] + "!"}, f"נשלח גוף שאינו ההקלדה על פתק 1: {sent}"
    expected[RESTORED[0]] = RESTORED_BODY[RESTORED[0]] + "!"
    assert _server_bodies(lp) == expected
    # הבקרה בסוף, כדי שעל קוד שאינו מחזיר את הערך הבדיקה תיכשל על מה שהגיע לשרת ולא עליה.
    assert _set_back_warnings(lp), "בקרה: הדפדפן לא החזיר ערכים לשדות — הבדיקה לא בדקה את מה שהתכוונה"
    assert not lp.errors, lp.errors
    lp.close()


# --- ערך שמגיע לשדה בלי קלט, כשהשדה כבר בעריכה -----------------------------------------------------------------------
#
# הבדיקות שלמעלה מגיעות לערך כזה דרך החזרת הטפסים של כרומיום, שרצה לפני שהמשתמש נוגע בפתק — ולכן הכניסה לעריכה כבר
# מחזירה את השדה לערך שלו. כאן הערך מגיע **אחרי** הכניסה לעריכה, ובדרך שאינה תלויה בהחזרת טפסים: כתיבה מעולם סקריפטים
# נפרד, כמו content script של תוסף דפדפן.

def _write_from_outside_the_page(page, selector, value):
    """מציב ערך בשדה **מחוץ לעולם של העמוד** — ``Page.createIsolatedWorld`` של CDP, העולם שבו רץ content script של תוסף.
    בעולם הזה האלמנט אינו נושא את תכונת ``value`` שהעמוד הגדיר עליו (``trackFieldValue`` ב-``sticky-notes.js``), ולכן
    ההשמה מגיעה ישר לערך הפנימי של השדה, בלי אירוע ``input`` — כמו ערך שהדפדפן עצמו מחזיר לשדה."""
    cdp = page.context.new_cdp_session(page)
    try:
        frame = cdp.send("Page.getFrameTree")["frameTree"]["frame"]["id"]
        world = cdp.send("Page.createIsolatedWorld", {"frameId": frame, "worldName": "outside-the-page"})
        cdp.send("Runtime.evaluate", {"contextId": world["executionContextId"], "expression":
                 f"document.querySelector({json.dumps(selector)}).value = {json.dumps(value)}"})
    finally:
        cdp.detach()


@pytest.mark.parametrize("field, selector, enter", [
    ("content", ".sticky-note-content", ".sticky-note-content"),
    ("title", ".sticky-note-title", ".sticky-note-edit-title"),
], ids=["תוכן הפתק", "שם הפתק"])
def test_text_that_reaches_a_field_in_edit_without_input_is_not_saved_with_the_next_keystroke(browser, client, field, selector,
                                                                                            enter):
    """המשתמש כבר בעריכה, ולשדה מגיע ערך בלי קלט. ההקלדה הבאה היא עריכה אמיתית, והשמירה שולחת את כל מה שבשדה — ולכן
    הערך הזר מוחזר **לפני** שהדפדפן מוסיף אליו את התו (``beforeinput``). לשרת מגיע הערך של הפתק עם מה שהוקלד."""
    own = {"content": "גוף סינתטי של הפתק", "title": "שם סינתטי"}
    foreign = {"content": "גוף סינתטי של פתק אחר", "title": "שם של פתק אחר"}[field]
    client.db.sticky_notes.docs.append(_doc(N1, own["content"], title=own["title"]))
    lp = LivePage(browser, client, BOARD_MANAGER)
    lp.wait_note(N1)
    lp.page.click(lp.sel(N1, enter))
    lp.page.wait_for_function("(sel) => document.activeElement === document.querySelector(sel)", arg=lp.sel(N1, selector))
    lp.page.keyboard.press("Control+End")
    since = len(lp.sent)
    _write_from_outside_the_page(lp.page, lp.sel(N1, selector), foreign)
    assert lp.page.eval_on_selector(lp.sel(N1, selector), SHOWN_JS) == foreign, "בקרה: הערך הגיע לשדה"
    assert lp.page.eval_on_selector(lp.sel(N1, selector), "e => e.value") == own[field], "קוד של העמוד קורא את הערך המוכר"
    assert not _set_back_warnings(lp), "בקרה: עד ההקלדה שום דבר לא החזיר את הערך"
    lp.page.keyboard.type("!")
    _wait_until(lp, lambda: lp.doc(N1)[field] != own[field], what="השמירה של ההקלדה הגיעה לשרת")
    lp.page.wait_for_timeout(800)
    sent = [fields[field] for req in lp.sent[since:] for fields in req.values() if field in fields]
    assert sent == [own[field] + "!"], f"נשלח ערך שאינו ההקלדה על הפתק: {sent}"
    assert lp.doc(N1)[field] == own[field] + "!"
    assert _set_back_warnings(lp), "בקרה: הערך הזר לא הוחזר — הבדיקה לא בדקה את מה שהתכוונה"
    assert not lp.errors, lp.errors
    lp.close()


# --- הקלדה במקלדת שמרכיבה טקסט (IME) ---------------------------------------------------------------------------------
#
# מקלדת וירטואלית, כמו כל מקלדת של טאבלט, אינה שולחת תו אחרי תו: היא מחזיקה בשדה "טקסט בהרכבה" ומחליפה אותו עד שהוא
# מאושר. השמה של קוד העמוד לשדה באמצע הייתה שוברת את ההרכבה. ``_localFields`` קורא ל-``_healFields`` בכל קריאה, ולכן
# מה שנבדק כאן הוא ש-``heal`` אינו כותב לשדה כשאין מה להחזיר — גם באמצע הרכבה, כשהערך בשדה משתנה בלי שהוא "סופי".
# ``Input.imeSetComposition`` של CDP מגיע ב-Blink לאותו מקום שאליו מגיעה מקלדת של אנדרואיד
# (``InputMethodController::SetComposition``). **מה שלא נבדק:** מקלדת אמיתית במכשיר.

#: סופר כל השמה לערך של תיבת תוכן של פתק דרך התכונה של הדפדפן — מה ש-``heal`` עושה כשהוא מחזיר ערך. נרשם לפני הסקריפטים
#: של העמוד, ולכן העוקב (``trackFieldValue``) עוטף את התכונה הסופרת.
COUNT_FIELD_WRITES_JS = """(() => { const d = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');
    window.__fieldWrites = 0;
    Object.defineProperty(HTMLTextAreaElement.prototype, 'value', { configurable: true, enumerable: d.enumerable,
      get() { return d.get.call(this); },
      set(v) { if (this.classList.contains('sticky-note-content')) window.__fieldWrites += 1; d.set.call(this, v); } }); })()"""


def test_reading_the_note_during_an_ime_composition_writes_nothing_to_the_field(browser, client):
    """באמצע הרכבה, כל מי ששואל "מה במסך" — ההכרעות של המנהל, ההחזרה של ``pageshow``, וסבב דגימה שלם — אינו כותב לתיבה,
    וההרכבה נמשכת: העדכון הבא של המקלדת מחליף את הטקסט שבהרכבה ולא נוסף אחריו, ומה שאושר נשמר."""
    own = "גוף סינתטי"
    client.db.sticky_notes.docs.append(_doc(N1, own))
    lp = LivePage(browser, client, BOARD_MANAGER, before_goto=lambda page: page.add_init_script(COUNT_FIELD_WRITES_JS))
    lp.wait_note(N1)
    box = lp.sel(N1, ".sticky-note-content")
    lp.page.click(box)
    lp.page.wait_for_function("(id) => window.__mgr.notes.get(id).editing === true", arg=N1)
    lp.page.keyboard.press("Control+End")
    lp.page.evaluate("""(sel) => { window.__composing = [];
        document.querySelector(sel).addEventListener('input', (ev) => window.__composing.push(ev.isComposing)); }""", box)
    cdp = lp.page.context.new_cdp_session(lp.page)
    try:
        cdp.send("Input.imeSetComposition", {"text": "של", "selectionStart": 2, "selectionEnd": 2})
        assert lp.page.eval_on_selector(box, SHOWN_JS) == own + "של", "בקרה: הטקסט שבהרכבה נמצא בתיבה"
        writes = lp.page.evaluate("() => window.__fieldWrites")
        lp.page.evaluate("""(id) => { const m = window.__mgr, e = m.notes.get(id);
            m._localFields(e); m._dirtyFields(e); m._isTouched(e); m._healAllFields(); }""", N1)
        lp.poll_now()
        assert lp.page.evaluate("() => window.__fieldWrites") == writes, "הקוד כתב לתיבה באמצע הרכבה"
        cdp.send("Input.imeSetComposition", {"text": "שלום", "selectionStart": 4, "selectionEnd": 4})
        assert lp.page.eval_on_selector(box, SHOWN_JS) == own + "שלום", "ההרכבה נשברה: הטקסט החדש נוסף במקום להחליף"
        cdp.send("Input.insertText", {"text": "שלום"})
    finally:
        cdp.detach()
    lp.wait_saved(N1, own + "שלום")
    assert lp.page.evaluate("() => window.__composing").count(True) >= 2, "בקרה: המקלדת ירתה input של הרכבה בכל עדכון"
    assert not _set_back_warnings(lp), _set_back_warnings(lp)
    assert not lp.errors, lp.errors
    lp.close()
