"""הכרטיס "גיבוי אוטומטי ל-Drive" בעמוד ההגדרות — בדפדפן אמיתי, על העמוד האמיתי.

**מה אמיתי ומה מדומה.** העמוד, ה-CSS וה-JavaScript מגיעים מהוובאפ (``admin_live_server``). התשובות של ``/api/drive/*`` נענות מ-``page.route``, אבל את התוכן שלהן בונות הפונקציות של השרת עצמו — ``card_status`` ו-``drive_backup_rows`` — על העדפות וגיבויים שהטסט קובע. כך שינוי בצורת התשובה נתפס כאן, ולא רק בצד אחד.

השעון של הדפדפן קבוע (``NOW``, אזור הזמן של ישראל), כי הכרטיס אומר "מחר" ו"לפני יומיים".

הטסטים מדולגים כשאין Chromium, וב-CI של ה-PR אין (``docs/testing.rst``).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

from _browser_harness import poll  # noqa: E402

#: יום רביעי, 09:20 בשעון ישראל — אותו רגע של המוקאפ.
NOW = datetime(2026, 12, 30, 7, 20, tzinfo=timezone.utc)
MB = 1024 * 1024
LINK = "https://drive.google.com/drive/folders/abc"
THEMES = ["classic", "ocean", "rose-pine-dawn", "dark", "dim", "nebula", "high-contrast"]


@pytest.fixture(scope="module")
def browser(chromium_executable):
    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(executable_path=chromium_executable) if chromium_executable else pw.chromium.launch()
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"אין Chromium זמין: {exc}")
        with b:
            yield b


class _Account:
    """החשבון שמאחורי ה-API: העדפות, וגיבויים שב-Drive."""

    def __init__(self, *, schedule="weekly", every_days=7, backups=10, last_days_ago=2, **prefs):
        from services.google_drive_service import DriveBackupFile

        self.connected = True
        last = NOW - timedelta(days=last_days_ago, hours=1, minutes=32)
        self.prefs = {"schedule_key": schedule, "schedule_next_at": (last + timedelta(days=every_days)).isoformat(), "last_backup_at": last.isoformat(), "last_attempt_at": last.isoformat(), "last_attempt_failure": None, **prefs}
        self.backups = [DriveBackupFile(id=f"b{n}", created_at=last - timedelta(days=every_days * n), size=int((8 - 0.02 * every_days * n) * MB)) for n in range(backups)]
        self.list_answer = None
        self.manual = []
        self.on_backup = lambda: None
        self.calls = []
        self.answers = {}

    def handle(self, route):
        from webapp.drive_backup_card import card_status, drive_backup_rows

        request = route.request
        path = request.url.split("/api/", 1)[1].split("?")[0]
        body = json.loads(request.post_data) if request.post_data else None
        self.calls.append((path, body))
        if path in self.answers:
            answer = self.answers[path]
            answer = answer() if callable(answer) else answer
            if answer == "abort":
                return route.abort()
            return self._json(route, *answer)
        if path == "drive/status":
            status = card_status(self.prefs, now=NOW) if self.connected else {}
            return self._json(route, {**status, "ok": True, "connected": self.connected, "needs_reconnect": bool(self.connected and self.prefs.get("auth_required_at")), "email": None, "schedule": self.prefs.get("schedule_key")})
        if path == "drive/backups":
            return self._json(route, {"ok": True, "folder": {"name": "גיבויי CodeKeeper", "link": LINK if self.backups else None}, "backups": drive_backup_rows(self.prefs, self.backups, now=NOW)})
        if path == "drive/keep":
            self.prefs["keep_backups"] = body["keep"]
            return self._json(route, {"ok": True, "keep": body["keep"]})
        if path == "drive/schedule":
            self.prefs.update(schedule_key=body["schedule"], schedule_next_at=None if body["schedule"] == "off" else (NOW + timedelta(days={"daily": 1, "monthly": 30}.get(body["schedule"], 7))).isoformat())
            return self._json(route, {"ok": True, "schedule": body["schedule"]})
        if path == "drive/backup-now":
            self.manual = ["running", "done"]
            self.on_backup()
            return self._json(route, {"ok": True, "status": "running"})
        if path == "drive/backup-status":
            return self._json(route, {"ok": True, "manual_backup_status": self.manual.pop(0) if len(self.manual) > 1 else self.manual[0], "manual_backup_error": None})
        if path == "drive/disconnect":
            self.connected = False
            return self._json(route, {"ok": True})
        raise AssertionError(f"בקשה לא צפויה: {path}")

    @staticmethod
    def _json(route, body, status=200):
        route.fulfill(status=status, content_type="application/json", body=json.dumps(body, ensure_ascii=False))

    def sent(self, path):
        return [body for called, body in self.calls if called == path]


@pytest.fixture
def open_card(browser, admin_live_server):
    contexts = []

    def _open(account, *, width=1000, height=1400, theme="classic", reduced=False, wait=True):
        context = browser.new_context(viewport={"width": width, "height": height}, timezone_id="Asia/Jerusalem", locale="he-IL", reduced_motion="reduce" if reduced else "no-preference")
        contexts.append(context)
        context.add_cookies([{"name": "session", "value": admin_live_server.session_cookie, "domain": "127.0.0.1", "path": "/"}])
        page = context.new_page()
        page.set_default_timeout(8000)
        page.clock.install(time=NOW)
        page.errors = []
        page.on("pageerror", lambda exc: page.errors.append(str(exc)))
        page.on("dialog", lambda dialog: dialog.accept())
        page.route("**/api/drive/**", account.handle)
        response = page.goto(f"{admin_live_server.base_url}/settings", wait_until="load")
        assert response is not None and response.status == 200
        page.evaluate("t => document.documentElement.setAttribute('data-theme', t)", theme)
        if wait:
            settled(page)
        return page

    yield _open
    for context in contexts:
        context.close()


def settled(page):
    """הרשימה הגיעה, או שיש הודעה סופית במקומה."""
    poll(page, """() => {
        const message = document.getElementById('drive-list-message');
        return !document.getElementById('drive-list').hidden
            || (!message.hidden && !!message.textContent && !message.textContent.startsWith('טוען')) || message.textContent;
    }""", "הרשימה נטענה")


def text(page, element_id):
    return page.evaluate("id => { const e = document.getElementById(id); return e.closest('[hidden]') ? null : e.innerText.replace(/[\\u2066-\\u2069]/g, '').trim(); }", element_id)


def rows(page, list_id):
    return page.evaluate("id => Array.from(document.querySelectorAll(`#${id} li`), li => Array.from(li.querySelectorAll('bdi'), b => b.textContent.replace(/[\\u2066-\\u2069]/g, '')))", list_id)


def test_a_weekly_backup_shows_what_the_mockup_shows(open_card):
    page = open_card(_Account())

    assert text(page, "drive-folder") == "גיבויי CodeKeeper"
    assert page.get_attribute("#drive-folder a", "href") == LINK
    assert (text(page, "drive-last-when"), text(page, "drive-last-text")) == ("לפני יומיים", "הצליח")
    assert (text(page, "drive-next-when"), text(page, "drive-next-note")) == ("יום שני, 4.1", "כל שבוע")
    assert text(page, "drive-list-total") == "10 גיבויים · 73.7 MB"
    # 5 ראשונים, מהחדש לישן, ו"עוד"
    assert rows(page, "drive-list")[0] == ["28.12.2026", "07:48", "8 MB"]
    assert len(rows(page, "drive-list")) == 5
    assert page.inner_text("#drive-list .drive-card__more").strip() == "עוד 5 גיבויים"
    # הגיבוי הבא הוא ה-11, ולכן הישן ביותר עובר
    assert text(page, "drive-trash-title") == "בגיבוי הבא יעבור לפח של Drive"
    assert text(page, "drive-trash-count") == "גיבוי אחד"
    assert rows(page, "drive-trash") == [["26.10.2026", "07:48", "6.7 MB"]]
    assert page.errors == []


def test_more_opens_the_rest_of_each_list_on_its_own(open_card):
    page = open_card(_Account(schedule="daily", every_days=1, backups=45, keep_backups=3))
    assert len(rows(page, "drive-trash")) == 5

    page.click("#drive-trash .drive-card__more")
    assert len(rows(page, "drive-trash")) == page.evaluate("() => parseInt(document.getElementById('drive-trash-count').textContent, 10)") > 7
    assert len(rows(page, "drive-list")) == 5

    page.click("#drive-list .drive-card__more")
    assert len(rows(page, "drive-list")) == 45
    assert page.is_hidden("#drive-list .drive-card__more")


@pytest.mark.parametrize(("backups", "shown", "more"), [(1, 1, None), (6, 6, None), (7, 5, "עוד 2 גיבויים")])
def test_a_short_list_is_never_cut(open_card, backups, shown, more):
    page = open_card(_Account(backups=backups))
    assert len(rows(page, "drive-list")) == shown
    button = page.inner_text("#drive-list .drive-card__more").strip() if page.is_visible("#drive-list .drive-card__more") else None
    assert button == more
    assert text(page, "drive-list-total").startswith("גיבוי אחד ·" if backups == 1 else f"{backups} גיבויים ·")


def test_the_stepper_updates_the_trash_list_at_once_and_saves_the_last_choice(open_card):
    account = _Account()
    page = open_card(account)

    for _ in range(3):
        page.click("#drive-keep-less")

    assert text(page, "drive-trash-title") == "בגיבוי הבא יעברו לפח של Drive"
    # N=7: הגיבוי הבא ושישה אחריו נשארים, ומה שאחריהם כבר ישן מחודש
    assert text(page, "drive-trash-count") == "4 גיבויים"
    assert text(page, "drive-next-effect") == "בגיבוי הבא 4 גיבויים יעברו לפח של Drive"
    assert len(rows(page, "drive-list")) == 5, "הרשימה של מה שיש עכשיו לא משתנה"
    poll(page, "() => document.getElementById('drive-keep-value').textContent === '7'", "7")
    for _ in range(40):
        if account.prefs.get("keep_backups") == 7:
            break
        page.wait_for_timeout(50)
    assert account.prefs["keep_backups"] == 7
    assert account.sent("drive/keep")[-1] == {"keep": 7}

    for _ in range(4):
        page.click("#drive-keep-more")
    assert text(page, "drive-trash-title") is None, "כשאין מה להעביר הכרטיס לא מופיע"


def test_the_stepper_stops_at_both_ends(open_card):
    page = open_card(_Account(keep_backups=4))
    page.click("#drive-keep-less")
    assert page.is_disabled("#drive-keep-less") and text(page, "drive-keep-value") == "3"

    page = open_card(_Account(keep_backups=29))
    page.click("#drive-keep-more")
    assert page.is_disabled("#drive-keep-more") and text(page, "drive-keep-value") == "30"


def test_the_number_in_the_window_is_the_number_that_was_chosen(open_card):
    page = open_card(_Account(keep_backups=12))
    page.click("#drive-keep-more")
    poll(page, """() => {
        const box = document.querySelector('.drive-card__reel').getBoundingClientRect();
        const seen = Array.from(document.querySelectorAll('#drive-keep-reel span')).filter(s => Math.abs(s.getBoundingClientRect().top - box.top) < 1).map(s => s.textContent);
        return seen.join() === '13' || seen;
    }""", "המספר בחלון")


def test_a_choice_that_was_not_saved_goes_back(open_card):
    account = _Account()
    account.answers["drive/keep"] = ({"ok": False, "error": "הבחירה לא נשמרה"}, 500)
    page = open_card(account)

    page.click("#drive-keep-less")

    poll(page, "() => !document.getElementById('drive-message').hidden", "הודעה")
    assert text(page, "drive-message") == "הבחירה לא נשמרה"
    assert text(page, "drive-keep-value") == "10"
    assert text(page, "drive-trash-count") == "גיבוי אחד"


def test_changing_the_schedule_moves_the_next_date_and_asks_for_the_list_again(open_card):
    account = _Account(backups=12)
    page = open_card(account)
    before = len(account.sent("drive/backups"))

    page.select_option("#drive-schedule-select", "daily")

    poll(page, "() => document.getElementById('drive-next-when').textContent.startsWith('מחר ב-') || document.getElementById('drive-next-when').textContent", "המועד החדש")
    assert text(page, "drive-next-note") == "כל יום"
    assert len(account.sent("drive/backups")) == before + 1

    page.select_option("#drive-schedule-select", "off")
    poll(page, "() => document.getElementById('drive-next-when').textContent === 'כבוי'", "כבוי")
    assert text(page, "drive-next-note") == "אין גיבוי מתוזמן"


def test_a_failed_backup_says_why_when_it_last_worked_and_when_it_tries_again(open_card):
    page = open_card(_Account(
        last_days_ago=7, last_attempt_at=(NOW - timedelta(minutes=17)).isoformat(), last_attempt_failure="storage_full",
        schedule_next_at=(NOW + timedelta(minutes=63)).isoformat(), consecutive_failures=1,
    ))

    assert text(page, "drive-last-when") == "לפני 17 דק׳"
    assert text(page, "drive-last-text") == "נכשל: אין מקום ב-Google Drive"
    assert text(page, "drive-last-success") == "הצליח לאחרונה לפני שבוע"
    assert text(page, "drive-full-note") == "גיבויים שכבר עברו לפח של Drive עדיין תופסים מקום, עד 30 יום"
    assert (text(page, "drive-next-when"), text(page, "drive-next-note")) == ("היום ב-10:23", "ניסיון חוזר")
    assert page.is_visible("#drive-last-result .drive-card__bad") and page.is_hidden("#drive-last-result .drive-card__ok")


def test_the_note_about_the_trash_appears_only_when_drive_is_full(open_card):
    page = open_card(_Account(last_attempt_failure="upload_failed"))
    assert text(page, "drive-last-text") == "נכשל: ההעלאה ל-Google Drive לא הושלמה"
    assert text(page, "drive-full-note") is None


def test_an_expired_connection_pauses_everything_and_asks_to_reconnect(open_card):
    account = _Account(auth_required_at=NOW.isoformat())
    page = open_card(account)

    assert page.is_visible("#drive-reconnect-warning")
    assert page.get_attribute("#drive-reconnect-warning a", "href") == "/api/drive/auth"
    assert page.is_hidden("#drive-connected-ok")
    assert page.is_disabled("#btn-drive-backup-now")
    assert (text(page, "drive-next-when"), text(page, "drive-next-note")) == ("מושהה", "עד חיבור מחדש")
    assert text(page, "drive-list-message") == "הרשימה תופיע אחרי חיבור מחדש"
    assert text(page, "drive-trash-title") is None
    assert account.sent("drive/backups") == [], "אין מה לשאול את גוגל"


def test_a_connection_that_turns_out_dead_while_loading_the_list_changes_the_card(open_card):
    account = _Account()

    def _rejected():
        account.prefs["auth_required_at"] = NOW.isoformat()
        return {"ok": False, "error": "auth_required"}, 409

    account.answers["drive/backups"] = _rejected
    page = open_card(account)

    assert page.is_visible("#drive-reconnect-warning")
    assert text(page, "drive-list-message") == "הרשימה תופיע אחרי חיבור מחדש"


@pytest.mark.parametrize("answer", ["abort", ({"ok": False, "error": "unavailable"}, 502)])
def test_when_google_does_not_answer_only_the_list_says_so(open_card, answer):
    account = _Account()
    account.answers["drive/backups"] = answer
    page = open_card(account)

    assert text(page, "drive-list-message") == "לא הצלחנו לטעון את הרשימה מ-Google Drive"
    assert text(page, "drive-last-text") == "הצליח"
    assert page.is_enabled("#btn-drive-backup-now")
    assert text(page, "drive-folder") == "גיבויי CodeKeeper" and page.query_selector("#drive-folder a") is None


def test_the_card_is_on_the_screen_before_google_answers(open_card):
    account = _Account()
    held = []
    page = None
    real = account.handle

    def _hold(route):
        if route.request.url.endswith("/api/drive/backups"):
            held.append(route)
        else:
            real(route)

    account.handle = _hold
    page = open_card(account, wait=False)
    poll(page, "() => !document.getElementById('drive-connected').hidden", "הכרטיס")
    poll(page, "() => document.getElementById('drive-list-message').textContent.startsWith('טוען')", "הודעת הטעינה")
    assert text(page, "drive-last-when") == "לפני יומיים"
    assert len(held) == 1
    real(held[0])
    settled(page)
    assert len(rows(page, "drive-list")) == 5


def test_before_the_first_backup(open_card):
    account = _Account(backups=0)
    account.prefs = {}
    page = open_card(account)

    assert text(page, "drive-last-when") == "עוד לא היה גיבוי" and text(page, "drive-last-text") is None
    assert text(page, "drive-list-message") == "עוד אין גיבויים בתיקייה הזו"
    assert text(page, "drive-folder") == "גיבויי CodeKeeper" and page.query_selector("#drive-folder a") is None
    assert page.input_value("#drive-schedule-select") == "off"


def test_backup_now_reports_in_the_card_and_the_old_backup_leaves_sideways(open_card):
    from services.google_drive_service import DriveBackupFile

    account = _Account()

    def _done():
        account.prefs.update(last_backup_at=NOW.isoformat(), last_attempt_at=NOW.isoformat())
        account.backups = [DriveBackupFile(id="new", created_at=NOW, size=8 * MB), *account.backups[:-1]]

    account.on_backup = _done
    page = open_card(account)
    page.click("#drive-list .drive-card__more")
    # רושם את השורות שהונפשו, ולאן
    page.evaluate("""() => {
        window.__left = [];
        const real = Element.prototype.animate;
        Element.prototype.animate = function (frames, timing) {
            if (this.classList.contains('drive-card__row')) window.__left.push([this.dataset.id, frames[1].transform]);
            return real.call(this, frames, timing);
        };
    }""")

    page.click("#btn-drive-backup-now")
    assert page.is_disabled("#btn-drive-backup-now") and page.inner_text("#btn-drive-backup-now") == "מגבה..."
    page.clock.run_for(2500)
    page.clock.resume()
    poll(page, "() => document.querySelectorAll('#drive-list li')[0].dataset.id === 'new'", "הרשימה החדשה")

    assert text(page, "drive-last-when") == "עכשיו"
    assert page.inner_text("#btn-drive-backup-now") == "גבה עכשיו ל-Drive" and page.is_enabled("#btn-drive-backup-now")
    # אותו גיבוי מופיע בשתי הרשימות, ובשתיהן הוא יוצא שמאלה
    assert page.evaluate("() => window.__left") == [["b9", "translateX(-32px)"]] * 2
    assert page.errors == []


def test_less_motion_means_no_motion(open_card):
    page = open_card(_Account(), reduced=True)
    page.click("#drive-keep-less")
    assert page.evaluate("() => document.getElementById('drive-keep-reel').style.transition") in ("none", "none 0s")
    assert page.evaluate("() => document.getElementById('drive-backup-section').getAnimations({subtree: true}).length") == 0


def test_disconnect_leaves_only_the_connect_button(open_card):
    page = open_card(_Account())
    page.click("#btn-drive-disconnect")
    poll(page, "() => !document.getElementById('drive-not-connected').hidden", "לא מחובר")
    assert page.is_hidden("#drive-connected") and page.is_hidden("#btn-drive-backup-now")


# --- הבורר והמראה ---


@pytest.mark.parametrize("select", ["drive-schedule-select", "disk-schedule-select"])
def test_the_schedule_list_opens_inside_the_page_with_the_menu_motion(open_card, select):
    page = open_card(_Account())
    if not page.evaluate("() => CSS.supports('appearance', 'base-select')"):
        pytest.skip("הדפדפן הזה לא מכיר base-select")
    page.click(f"#{select}")
    seen = page.evaluate("""id => {
        const options = Array.from(document.getElementById(id).options);
        return options.map(o => { const s = getComputedStyle(o); return [s.animationName, s.animationDelay, o.getBoundingClientRect().height, s.color]; });
    }""", select)
    assert [name for name, *_ in seen] == ["menuItemSpringIn, menuItemFadeIn"] * 6
    assert [delay for _, delay, *_ in seen] == ["0s", "0.055s", "0.11s", "0.165s", "0.22s", "0.275s"]
    assert all(height >= 40 for _, _, height, _ in seen)
    assert {color for *_, color in seen} == {"rgb(17, 24, 39)"}, "טקסט כהה על הרשימה הלבנה"


@pytest.mark.parametrize("width", [360, 390, 768, 1472])
def test_nothing_overflows_the_card(open_card, width):
    page = open_card(_Account(schedule="daily", every_days=1, backups=45, keep_backups=3, last_attempt_failure="storage_full"), width=width)
    over = page.evaluate("""() => {
        const card = document.getElementById('drive-backup-section').getBoundingClientRect();
        return Array.from(document.querySelectorAll('#drive-backup-section *')).filter(e => {
            const r = e.getBoundingClientRect();
            return r.width && !e.closest('.drive-card__spoken') && (r.left < card.left - 1 || r.right > card.right + 1);
        }).map(e => e.id || e.className);
    }""")
    assert over == []
    assert page.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth")


_CONTRAST = """selector => {
    // יחס הניגודיות של כל טקסט שתואם ל-``selector``, מהחלש לחזק. הרקע שמאחוריו: כל הרקעים השקופים מהגוף ופנימה, אחד על השני,
    // ועל כל צבע שבמעבר הצבעים של העמוד בנפרד
    const canvas = document.createElement('canvas'); canvas.width = canvas.height = 1;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    const paint = (color, alpha = 1) => { ctx.globalAlpha = alpha; ctx.fillStyle = color; ctx.fillRect(0, 0, 1, 1); };
    const lum = ([r, g, b]) => { const f = c => { c /= 255; return c <= .03928 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4; }; return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
    const body = getComputedStyle(document.body);
    const out = [];
    for (const e of document.querySelectorAll(selector)) {
        const own = Array.from(e.childNodes).some(n => n.nodeType === 3 && n.textContent.trim());
        if (!own || !e.getClientRects().length || e.closest('.drive-card__spoken, select, .btn')) continue;
        const chain = []; for (let n = e; n !== document.body; n = n.parentElement) chain.unshift(getComputedStyle(n));
        for (const page of body.backgroundImage.match(/rgba?\\([^()]*\\)/g) || [body.backgroundColor]) {
            paint(page);
            for (const s of chain) {
                paint(s.backgroundColor);
                for (const c of s.backgroundImage.match(/(?:rgba?|color)\\([^()]*\\)/g) || []) { paint(c); break; }
            }
            const back = lum(ctx.getImageData(0, 0, 1, 1).data);
            // ``opacity`` של אב מחליש את הטקסט: כך צבועים ההסברים בכרטיסים האחרים בעמוד
            paint(getComputedStyle(e).color, chain.reduce((all, s) => all * s.opacity, 1));
            const front = lum(ctx.getImageData(0, 0, 1, 1).data);
            out.push([Math.round(((Math.max(back, front) + .05) / (Math.min(back, front) + .05)) * 100) / 100, e.id || e.className || e.tagName, e.textContent.trim().slice(0, 30)]);
        }
    }
    return out.sort((a, b) => a[0] - b[0]).slice(0, 3);
}"""

#: המשטחים שהכרטיסים של הגיבוי מוסיפים לעמוד.
SURFACES = [".drive-card__tile", "#drive-list", "#drive-trash", "#drive-list-message", ".drive-card__keep", "#drive-schedule-select", "#disk-schedule-select"]


@pytest.mark.parametrize("theme", [theme for theme in THEMES if theme != "high-contrast"])
def test_the_surfaces_are_the_glass_of_the_page(open_card, theme):
    """כרטיס בתוך כרטיס צבוע בעמוד הזה ב-``--glass``, ו-``--code-bg`` שמור לבלוקי קוד. לניגודיות הגבוהה יש רקע ומסגרת משלה."""
    page = open_card(_Account(keep_backups=3), theme=theme)
    page.wait_for_timeout(400)  # מעבר הצבעים של ``dark-mode.css`` אחרי החלפת הערכה
    seen = page.evaluate("""selectors => {
        const look = e => { const s = getComputedStyle(e); return [s.backgroundColor, s.borderTopColor, s.borderTopWidth]; };
        const glass = document.createElement('div');
        glass.style.cssText = 'background: var(--glass); border: 1px solid var(--glass-border)';
        document.body.append(glass);
        return [look(glass), Object.fromEntries(selectors.map(s => [s, look(document.querySelector(s))]))];
    }""", SURFACES)
    glass, surfaces = seen
    tinted = surfaces.pop("#drive-trash")
    assert surfaces == {selector: glass for selector in SURFACES if selector != "#drive-trash"}
    # הגוון של האזהרה יושב מעל אותו רקע, ורק המסגרת בצבע שלו
    assert tinted[0] == glass[0] and tinted[1] != glass[1] and tinted[2] == "1px"


@pytest.mark.parametrize("theme", THEMES)
def test_the_text_inside_the_tiles_and_lists_reads_in_every_theme(open_card, theme):
    """הטקסט על המשטחים של הכרטיס לא חלש מהטקסט בכרטיס הפנימי "גופן הפתקים", שיושב על אותו משטח.

    השוואה ולא סף קבוע: ב-classic כל כרטיס בעמוד הוא טקסט לבן על סגול בהיר, מתחת ל-4.5:1. הסף חל רק על מה שהכרטיס הזה מוסיף, הגוון של "יעברו לפח": הוא לא מוריד שורה מתחת ל-4.5, אלא אם אותה שורה נמוכה ממנו גם בלי הגוון.
    """
    page = open_card(_Account(last_days_ago=7, last_attempt_failure="storage_full", keep_backups=3), theme=theme)
    page.wait_for_timeout(400)  # מעבר הצבעים של ``dark-mode.css`` אחרי החלפת הערכה

    def weakest(selector):
        return page.evaluate(_CONTRAST, selector)

    ours, inner_card = weakest(".drive-card__tile *, .drive-card__list *, .drive-card__list-message, .drive-card__reel *"), weakest("#stickyFontsCard *")
    assert ours[0][0] >= inner_card[0][0], (ours, inner_card)
    plain, tinted = weakest("#drive-list *"), weakest("#drive-trash *")
    assert tinted[0][0] >= min(4.5, plain[0][0]), (tinted, plain)
