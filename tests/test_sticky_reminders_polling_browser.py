"""קצב הדגימה של בועת התזכורות — נמדד בדפדפן אמיתי.

**למה זו חייבת להיות בדיקת דפדפן.** ההשהיה שהסקריפט מבקש מגיעה ל-
``setTimeout``, וזו פונקציה של הדפדפן עם התנהגות שאינה בחתימה: הארגומנט
מומר ל-int32 חתום, ולכן כל ערך מעל 2,147,483,647 מילישניות (כ-24.8 ימים)
**גולש**. תזכורת שנקבעה לעוד חודשיים מייצרת בדיוק ערך כזה, והתוצאה היא
טיימר שנורה בזמן שרירותי — או מיד. מקור: MDN, ``Window.setTimeout``, סעיף
"Maximum delay value".

בדיקת יחידה על חישוב ההשהיה הייתה עוברת בשמחה על הערך הגולש, כי בפייתון
אין גבול כזה. רק הדפדפן אוכף אותו.

**ריצת הבקרה.** ``test_removing_the_clamp_breaks_the_long_delay`` מריץ את
אותו סקריפט בלי ה-clamp ודורש שהערך **כן** יחרוג. בלי זה, שינוי עתידי היה
יכול להפוך את הבדיקה לחסרת משמעות בשקט — היא הייתה ממשיכה לעבור בלי לבדוק
כלום.

הסקריפט נחלץ מ-``base.html`` עצמו ולא מועתק לכאן, כדי שהבדיקה תיפול כשהוא
משתנה. מדולג בשקט כשאין Chromium; ``chromium_executable`` מגיע מ-
``tests/conftest.py``.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

from _mutation import mutate as _mutate  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
BASE_TEMPLATE = REPO_ROOT / "webapp" / "templates" / "base.html"
#: שרשרת הדגימה המשותפת — ``base.html`` טוען אותה ב-head, לפני הבלוק. חלק מהמוטציות תופסות שורות בה.
VISIBLE_POLL = REPO_ROOT / "webapp" / "static" / "js" / "utils" / "visible-poll.js"

#: הגבול שמעליו ``setTimeout`` גולש. ראו את הדוקסטרינג למעלה.
INT32_MAX_MS = 2147483647

MIN_POLL_MS = 60 * 1000
MAX_POLL_MS = 30 * 60 * 1000

#: ה-DOM המינימלי שהסקריפט מחפש כדי לתלות עליו את הבועה.
PAGE = """<!doctype html><html lang="he"><head><meta charset="utf-8"></head><body>
  <a class="nav-link" href="/settings">הגדרות</a>
  <button class="mobile-menu-toggle">תפריט</button>
</body></html>"""

#: מחליף את ``fetch`` ואת ``setTimeout`` לפני שהסקריפט רץ, כדי לקרוא את
#: ההשהיה שהוא באמת ביקש. ה-``setTimeout`` האמיתי נקרא עם שעה, כדי שהטיימר
#: לא יירה בזמן הבדיקה ויציף את הרשימה.
HARNESS = """
window.__delays = [];
const _st = window.setTimeout;
window.setTimeout = function(fn, ms){ window.__delays.push(ms); return _st(fn, 3600000); };
window.fetch = async function(){
  const status = window.__status || 200;
  return { ok: status < 400, status, headers: { get: () => null }, json: async () => window.__reply };
};
"""


def _polling_script() -> str:
    """הסקריפט האמיתי מתוך ``base.html``, לא העתק שלו — ולפניו שרשרת הדגימה המשותפת, כמו בעמוד.

    ``base.html`` טוען את ``utils/visible-poll.js`` ב-head ואת הבלוק בסוף העמוד; כאן שניהם נכנסים
    ל-``page.evaluate`` אחד, באותו סדר. מוטציה תופסת עוגן שמופיע פעם אחת בדיוק בצירוף.
    """
    src = BASE_TEMPLATE.read_text(encoding="utf-8")
    marker = "(function initStickyRemindersIndicator(){"
    start = src.index(marker)
    end = src.index("})();", start) + len("})();")
    script = src[start:end]
    assert "{%" not in script and "{{" not in script, "תחביר Jinja דלף לתוך בלוק ה-JS"
    return VISIBLE_POLL.read_text(encoding="utf-8") + "\n" + script


def _with_fetch_timeout(script: str, ms: int) -> str:
    """תקרת הבקשה מקוצרת בעותק.

    ``AbortSignal.timeout`` הוא של הדפדפן ואינו ניתן לזיוף ב-``page.clock`` —
    אבל הקבוע שמוזן לו ניתן לקיצור, וכך טסט שממתין לתקרה נמשך מילישניות ולא
    15 שניות.
    """
    return _mutate(script, FETCH_TIMEOUT_LINE, f"const FETCH_TIMEOUT_MS = {ms};")


def _summary(**overrides):
    reply = {
        "ok": True,
        "has_due": False,
        "count_due": 0,
        "next_in_seconds": None,
    }
    reply.update(overrides)
    return reply


def _requested_delay(chromium_executable, reply, script, status: int = 200) -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium_executable)
        try:
            page = browser.new_page()
            page.set_content(PAGE)
            page.evaluate(HARNESS)
            page.evaluate(f"window.__reply = {json.dumps(reply)};")
            page.evaluate(f"window.__status = {int(status)};")
            page.evaluate(script)
            page.wait_for_function("window.__delays.length > 0", timeout=5000)
            return page.evaluate("window.__delays")[-1]
        finally:
            browser.close()


@pytest.mark.parametrize(
    "name,reply,expected",
    [
        ("אין תזכורות כלל", _summary(), MAX_POLL_MS),
        ("התזכורת הבאה בעוד שתי דקות", _summary(next_in_seconds=120), 120 * 1000),
        ("קרובה מדי — נתפסת ברצפה", _summary(next_in_seconds=10), MIN_POLL_MS),
        ("רחוקה מדי — נתפסת בתקרה", _summary(next_in_seconds=5_184_000), MAX_POLL_MS),
        (
            "יש תזכורת בשלה",
            _summary(has_due=True, count_due=3, next={"note_id": "n1", "file_id": "f1", "remind_at": None}),
            MAX_POLL_MS,
        ),
    ],
)
def test_client_schedules_from_the_server_answer(chromium_executable, name, reply, expected):
    """הלקוח דוגם לפי מה שהשרת אמר, ובתוך גבולות בטוחים."""
    delay = _requested_delay(chromium_executable, reply, _polling_script())
    assert delay == expected, f"{name}: ביקש {delay}, ציפינו ל-{expected}"
    assert delay <= INT32_MAX_MS, f"{name}: {delay} חורג מגבול ה-int32 של setTimeout"


def test_a_server_error_retries_soon_rather_than_sleeping(chromium_executable):
    """500 אינו "אין תזכורות" — הלקוח חוזר לרצפה, לא לתקרה.

    כשל בצד השרת הוא "לא ידוע". לקוח שנרדם לחצי שעה על תקלה חולפת מאריך
    אותה בדיוק בחצי שעה מבחינת המשתמש.
    """
    delay = _requested_delay(chromium_executable, _summary(), _polling_script(), status=500)
    assert delay == MIN_POLL_MS, f"אחרי 500 ביקש {delay} במקום {MIN_POLL_MS}"


def test_removing_the_clamp_breaks_the_long_delay(chromium_executable):
    """ריצת בקרה: בלי ה-clamp, תזכורת רחוקה חורגת מגבול ה-int32.

    זה מה שהופך את הבדיקה שמעליה לראיה ולא לירוק. אם המוטציה הזו מפסיקה
    לחרוג, הבדיקה כבר אינה מודדת את מה שהיא מתיימרת למדוד.
    """
    script = _polling_script()
    clamped = "const delay = Math.min(maxMs, Math.max(minMs, safe));"
    assert script.count(clamped) == 1, "ה-clamp לא נמצא בסקריפט — הבדיקה אינה תקפה יותר"
    mutated = script.replace(clamped, "const delay = safe;")

    delay = _requested_delay(chromium_executable, _summary(next_in_seconds=5_184_000), mutated)
    assert delay > INT32_MAX_MS, (
        "המוטציה לא ייצרה חריגה — כלומר הבדיקה למעלה אינה מסוגלת לתפוס את הבאג"
    )


# ---------------------------------------------------------------------------
# שרשרת הדגימה במצבי כשל — ההסלמה, 401, timeout, חפיפה, והחלונית.
#
# ה-harness כאן שונה מזה שלמעלה: ה-``setTimeout`` המדומה **מפעיל** את
# ``fireFirst`` הטיימרים הראשונים אחרי ההשהיה האמיתית שביקשו, כדי שהשרשרת
# תתקדם ונמדוד רצף, ואז חונה. ``fetch`` המדומה יודע להיכשל בכל הצורות
# שהקוד מבחין ביניהן, ומכבד ``opts.signal`` — כי ``AbortSignal.timeout`` הוא
# של הדפדפן, ו-``page.clock`` של Playwright אינו מזייף אותו (מתועד: הוא מכסה
# Date/setTimeout/rAF/performance בלבד). לכן הקבוע שמוזן לו מקוצר בעותק
# (``_with_fetch_timeout``), והערך האמיתי נאכף ב-``test_sticky_reminders_polling_source.py``
# — קובץ שאינו דפדפן, כי כאן כל בדיקה חייבת להגיע לשער ``chromium_executable``.
# ---------------------------------------------------------------------------

CHAIN_HARNESS = """
window.__delays = [];
window.__calls = [];
window.__fired = 0;
window.__abortReason = null;
const _st = window.setTimeout;
window.setTimeout = function(fn, ms){
  window.__delays.push(ms);
  if (window.__fired < (window.__fireFirst || 0)) { window.__fired++; return _st(fn, ms); }
  return _st(fn, 3600000);
};
window.fetch = async function(url, opts){
  const u = String(url);
  const isList = u.indexOf('/reminders/list') !== -1;
  const reqBody = (opts && opts.body) ? String(opts.body) : '';
  window.__calls.push({ url: u, hasSignal: !!(opts && opts.signal), t: Date.now(), body: reqBody });
  // לחיצה על פריט בחלונית מנווטת מיד אחרי ה-ack, והדף נעלם עם window.__calls —
  // sessionStorage שורד ניווט באותו מקור (ועל about:blank הוא זורק, ולכן ה-try).
  if (u.indexOf('/reminders/ack') !== -1) { try { sessionStorage.setItem('__ackBody', reqBody); } catch (_) {} }
  // ביטול התראה מחכה לתשובת ה-ack, ולכן יש לה תוכנית משלה — לפי ``note_id``, ו-'*' לכל השאר. בלי תוכנית:
  // 200 ו-``{ok: true}``. 'hold' מחזיק את התשובה עד ``window.__releaseAcks()``; 'stall' מכבד את הסיגנל.
  if (u.indexOf('/reminders/ack') !== -1 && window.__ackPlan) {
    let note = '';
    try { note = JSON.parse(reqBody).note_id; } catch (_) {}
    const plan = window.__ackPlan[note] || window.__ackPlan['*'] || { status: 200, body: { ok: true } };
    if (plan.mode === 'reject') { throw new TypeError('Failed to fetch'); }
    if (plan.mode === 'stall') {
      return new Promise((resolve, reject) => {
        if (opts && opts.signal) { opts.signal.addEventListener('abort', () => reject(opts.signal.reason)); }
      });
    }
    const st = plan.status || 200;
    const ackRes = {
      ok: st < 400, status: st, headers: { get: () => null },
      json: async () => { if (plan.mode === 'bad_json') { throw new SyntaxError('Unexpected token <'); } return plan.body; },
    };
    if (plan.mode === 'hold') {
      return new Promise((resolve) => {
        (window.__heldAcks = window.__heldAcks || []).push(() => resolve(ackRes));
        window.__releaseAcks = () => { (window.__heldAcks || []).splice(0).forEach((f) => f()); };
      });
    }
    return ackRes;
  }
  const mode = isList ? (window.__listMode || 'status') : (window.__mode || 'status');
  if (mode === 'reject') { throw new TypeError('Failed to fetch'); }
  if (mode === 'stall') {
    return new Promise((resolve, reject) => {
      if (opts && opts.signal) {
        opts.signal.addEventListener('abort', () => {
          window.__abortReason = opts.signal.reason && opts.signal.reason.name;
          reject(opts.signal.reason);
        });
      }
    });
  }
  let status;
  if (isList) { status = window.__listStatus || 200; }
  else if (Array.isArray(window.__statuses)) {
    const i = window.__statusIdx || 0; window.__statusIdx = i + 1;
    status = window.__statuses[Math.min(i, window.__statuses.length - 1)];
  } else { status = window.__status || 200; }
  const body = isList ? (window.__listReply || null) : (window.__reply || null);
  const res = {
    ok: status < 400, status,
    headers: { get: () => null },
    json: async () => { if (mode === 'bad_json') { throw new SyntaxError('Unexpected token'); } return body; }
  };
  // 'hold': התשובה מוכנה אבל ממתינה עד ש-window.__release() נקרא — כדי למדוד
  // מה קורה לתשובה שמגיעה אחרי שהשרשרת כבר נעצרה.
  if (mode === 'hold') { return new Promise((resolve) => { window.__release = () => resolve(res); }); }
  return res;
};
Object.defineProperty(document, 'visibilityState', { get: () => 'visible', configurable: true });
"""

#: עמוד שכבר יש בו בועה, כדי ש"הבועה הוסרה" יהיה טענה ולא תיאור של כלום.
PAGE_WITH_BUBBLE = PAGE.replace(
    '<a class="nav-link" href="/settings">הגדרות</a>',
    '<a class="nav-link" href="/settings">הגדרות<span class="notif-bubble" data-kind="reminder">1</span></a>',
)
assert PAGE_WITH_BUBBLE != PAGE, "העוגן לזריעת הבועה לא נמצא ב-PAGE — 'הבועה הוסרה' היה עובר על עמוד ריק"

#: השורות שהמוטציות תופסות. כולן חייבות להופיע פעם אחת בדיוק בסקריפט.
MIN_LINE = "const MIN_POLL_MS = 60 * 1000;"
MAX_LINE = "const MAX_POLL_MS = 30 * 60 * 1000;"
ESCALATION = "minMs * 2 ** (consecutiveFailures - 1)"
RESET_ON_SUCCESS = "ctx.succeeded();\n    if (!j.has_due) {"
STOP_ON_401 = "if (r.status === 401) { removeDot(); return ctx.sessionEnded(); }"
SIGNAL_LINE = "o.signal = AbortSignal.timeout(fetchTimeoutMs);"
#: הגארד כולו — כולל זכירת החידוש שהגיע כשהשרשרת עצורה (``renewalRequested``), שחי בתוכו.
INFLIGHT_GUARD = "if (inFlight) {\n        if (stopped) { renewalRequested = true; }\n        return;\n      }"
STAMP_THEN_FETCH = "lastPollAt = Date.now();\n        return await run(makeCtx(gen));"
CATCH_BACKS_OFF = "} catch (e) { if (gen !== chainGen || destroyed) { return staleAfterStop(); } return failAndBackOff(e); }"
STOP_BUMPS_GEN = "      stopped = true;\n      chainGen += 1;"
KEEP_BADGE_ON_429 = "if (r.status === 429) { return ctx.rateLimited(r, 15 * 60 * 1000); }"
DUE_USES_SERVER_DELAY = (
    "    // ייראו תוך כדי, ולא אחרי חצי שעה. שרת ישן שלא שולח ערך ← התקרה.\n"
    "    return requestedDelay(j);"
)
POPOVER_UNKNOWN = "openPopover(target, (lj && lj.ok) ? lj : { error: true });"
FLOOR_SKIPS_WHEN_STOPPED = "if (!stopped && Date.now() - lastPollAt < floorMs) { return; }"
LOG_ON_FAILURE = (
    "      console.warn(`[${name}] poll failed (#${consecutiveFailures}) — "
    "retry in ${backoffMs} ms:`, reason);"
)
#: הכשל שהבלוק מדווח על תשובת שגיאה — כאן מוטציה מוסיפה לו ``removeDot()``, כי הפונקציה שמגיבה לכשל
#: עברה לשרשרת המשותפת, ושם אין בועה להסיר.
FAIL_ON_ERROR_STATUS = "if (!r.ok) { return ctx.fail(r.status); }"
FETCH_TIMEOUT_LINE = "const FETCH_TIMEOUT_MS = 15 * 1000;"
ABORT_FALLBACK = "} else if (typeof AbortController === 'function') {"
BAD_BODY_CHECK = "if (!j || !j.ok) { return ctx.fail('bad body'); }"
LATEST_CLICK = "const gen = ++listGen;"
LIST_CATCH_REPORTS = (
    "        console.warn('[sticky-reminders] list fetch failed:', e);\n"
    "        openPopover(target, { error: true });"
)
NO_ABORT_TIMEOUT = "AbortSignal.timeout = undefined;"
STOP_CLEARS_TIMER = (
    "      try { if (pollTimer) { clearTimeout(pollTimer); } } catch (_) { /* ידית שכבר פקעה — אין מה לבטל */ }\n"
    "      pollTimer = null;\n    }"
)
LIST_401_STOPS = (
    "if (lr.status === 401) { removeDot(); chain.stop(); "
    "openPopover(target, { unauthorized: true }); return; }"
)


def _shrunk(script: str, min_ms: int, max_ms: int) -> str:
    """קבועים קטנים כדי שהשרשרת תתקדם בזמן אמיתי.

    אי אפשר להמתין חצי שעה בטסט. הצורה — כפול בכל כשל עד תקרה — היא מה
    שנמדד כאן; הערכים 60000 ו-1800000 עצמם נבדקים בטסטי הרצפה והתקרה שלמעלה.
    """
    s = _mutate(script, MIN_LINE, f"const MIN_POLL_MS = {min_ms};")
    return _mutate(s, MAX_LINE, f"const MAX_POLL_MS = {max_ms};")


@contextmanager
def _chain(
    chromium_executable, script: str, *, seed_bubble: bool = False, setup_js: str = "",
    console_sink: list | None = None, **window_vars,
):
    """מרים דפדפן, מזריק את ה-harness ואת המשתנים, ומריץ את הסקריפט.

    ``setup_js`` רץ אחרי ה-harness ולפני הסקריפט (למשל מחיקת יכולת דפדפן), ו-``console_sink``
    אוסף את הודעות הקונסול כזוגות ``(type, text)`` — כולל אלה שנרשמות בזמן ההרצה הראשונה.
    """
    with sync_playwright() as p:
        browser = (
            p.chromium.launch(executable_path=chromium_executable) if chromium_executable else p.chromium.launch()
        )
        try:
            page = browser.new_page()
            if console_sink is not None:
                page.on("console", lambda m: console_sink.append((m.type, m.text)))
            page.set_content(PAGE_WITH_BUBBLE if seed_bubble else PAGE)
            page.evaluate(CHAIN_HARNESS)
            if setup_js:
                page.evaluate(setup_js)
            page.evaluate(f"Object.assign(window, {json.dumps(window_vars)});")
            page.evaluate(script)
            yield page
        finally:
            browser.close()


def _delays(page):
    return page.evaluate("window.__delays")


def _calls(page):
    return page.evaluate("window.__calls")


def _focus(page):
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")


# --- הסלמה ואיפוס -----------------------------------------------------------

def test_server_errors_escalate_toward_the_ceiling(chromium_executable):
    """500 אחרי 500: ההמתנה מכפילה את עצמה עד התקרה, ולא נשארת ברצפה.

    לפני התיקון כל כשל החזיר את הרצפה — 60 שניות, לנצח — כלומר 1440 בקשות
    ביממה לטאב מול 288 של ה-``setInterval`` שהוחלף, ודווקא כשהשרת נופל.
    """
    script = _shrunk(_polling_script(), 1, 40)
    with _chain(chromium_executable, script, __status=500, __fireFirst=7) as page:
        page.wait_for_function("window.__delays.length >= 8", timeout=8000)
        assert _delays(page) == [1, 2, 4, 8, 16, 32, 40, 40], _delays(page)
        # בקרת שפיות: כל מחזור באמת שלח בקשה — ה-backoff לא קיצר את הדרך.
        assert len(_calls(page)) == 8, len(_calls(page))


def test_a_success_resets_the_escalation(chromium_executable):
    """תשובה תקינה אחרי כשלים מאפסת את המונה — הכשל הבא מתחיל מהרצפה.

    בלי האיפוס, מצב הדיכוי מהתקלה הקודמת מרעיל את החלון הבא: כשל בודד
    שבועיים אחרי outage היה נענש כאילו הוא החמישי ברצף.
    """
    script = _shrunk(_polling_script(), 1, 40)
    statuses = [500, 500, 200, 500]
    with _chain(chromium_executable, script, __statuses=statuses, __reply=_summary(), __fireFirst=3) as page:
        page.wait_for_function("window.__delays.length >= 4", timeout=8000)
        assert _delays(page) == [1, 2, 40, 1], _delays(page)


def test_flattening_the_escalation_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי הכפלה — הרצף שטוח, והטסט למעלה חייב ליפול."""
    script = _mutate(_shrunk(_polling_script(), 1, 40), ESCALATION, "minMs * 1")
    with _chain(chromium_executable, script, __status=500, __fireFirst=7) as page:
        page.wait_for_function("window.__delays.length >= 8", timeout=8000)
        assert _delays(page) == [1] * 8, _delays(page)


def test_dropping_the_reset_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי איפוס — הכשל שאחרי ההצלחה ממשיך את ההסלמה."""
    script = _mutate(_shrunk(_polling_script(), 1, 40), RESET_ON_SUCCESS, "if (!j.has_due) {")
    statuses = [500, 500, 200, 500]
    with _chain(chromium_executable, script, __statuses=statuses, __reply=_summary(), __fireFirst=3) as page:
        page.wait_for_function("window.__delays.length >= 4", timeout=8000)
        assert _delays(page) == [1, 2, 40, 4], _delays(page)


# --- 401 ---------------------------------------------------------------------

def test_401_stops_the_chain_and_removes_the_badge(chromium_executable):
    """הסשן נגמר: אין טיימר, והבועה יורדת. לא "עוד ניסיון בעוד דקה".

    ``require_auth`` עונה 401 לפני מגביל הקצב, ולכן טאב שנשאר פתוח אחרי
    התנתקות היה שולח בקשה בכל דקה עד שייסגר, ושום דבר לא בלם אותו.
    """
    with _chain(chromium_executable, _polling_script(), seed_bubble=True, __status=401) as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        page.wait_for_timeout(300)
        assert _delays(page) == [], _delays(page)
        assert page.evaluate("document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is None


def test_after_401_the_next_attempt_is_the_next_focus(chromium_executable):
    """"מתי הניסיון הבא כן יוצא": בחזרה ללשונית, מיד, ועדיין בלי טיימר.

    ברצפה האמיתית של דקה, בכוונה. הרצפה נועדה למעברים בין אפליקציות בזמן
    ששרשרת חיה; במצב עצור אין שרשרת, והפוקוס הוא המסלול היחיד חזרה — ולכן
    הוא מנסה גם שניות אחרי ה-401. כך התחברות בלשונית אחרת מחיה את הבועה
    בלי רענון. לפני התיקון פוקוס בתוך הדקה נבלע ברצפה, בעוד התיעוד ושתי
    הערות בקוד הבטיחו "פעם אחת בכל חזרה ללשונית".
    """
    with _chain(chromium_executable, _polling_script(), __status=401) as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        page.wait_for_timeout(300)
        _focus(page)
        page.wait_for_timeout(500)
        assert len(_calls(page)) == 2, len(_calls(page))
        assert _delays(page) == [], _delays(page)


def test_applying_the_floor_while_stopped_breaks_the_test(chromium_executable):
    """ריצת בקרה: הרצפה חלה גם במצב עצור — הפוקוס בתוך הדקה נבלע."""
    script = _mutate(
        _polling_script(), FLOOR_SKIPS_WHEN_STOPPED, "if (Date.now() - lastPollAt < MIN_POLL_MS) { return; }"
    )
    with _chain(chromium_executable, script, __status=401) as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        page.wait_for_timeout(300)
        _focus(page)
        page.wait_for_timeout(500)
        assert len(_calls(page)) == 1, len(_calls(page))


def test_the_inflight_guard_holds_while_the_floor_is_bypassed(chromium_executable):
    """במצב עצור הרצפה עקופה — אבל בקשה באוויר עדיין חוסמת פוקוס נוסף.

    401 עוצר; הפוקוס הבא שולח בקשה שנתקעת; שלושה פוקוסים נוספים בזמן שהיא
    באוויר אינם שולחים כלום. הגארד inFlight אינו תלוי ברצפה.
    """
    with _chain(chromium_executable, _polling_script(), __status=401) as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        page.wait_for_timeout(200)
        page.evaluate("window.__mode = 'stall'")
        _focus(page)
        page.wait_for_function("window.__calls.length >= 2", timeout=8000)
        for _ in range(3):
            _focus(page)
        page.wait_for_timeout(300)
        assert len(_calls(page)) == 2, len(_calls(page))


def test_dropping_the_inflight_guard_while_stopped_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי הגארד, במצב עצור כל פוקוס פותח עוד בקשה תקועה."""
    script = _mutate(_polling_script(), INFLIGHT_GUARD, "")
    with _chain(chromium_executable, script, __status=401) as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        page.wait_for_timeout(200)
        page.evaluate("window.__mode = 'stall'")
        _focus(page)
        page.wait_for_function("window.__calls.length >= 2", timeout=8000)
        for _ in range(3):
            _focus(page)
        page.wait_for_function("window.__calls.length >= 3", timeout=8000)
        assert len(_calls(page)) >= 3, len(_calls(page))


def test_dropping_the_401_branch_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי הענף — 401 מסלים כמו כל כשל ודורך טיימר."""
    script = _mutate(_polling_script(), STOP_ON_401, "")
    with _chain(chromium_executable, script, seed_bubble=True, __status=401) as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=8000)
        assert _delays(page) == [MIN_POLL_MS], _delays(page)


# --- timeout על בקשה תקועה ------------------------------------------------------

def test_a_stalled_request_times_out_and_the_chain_survives(chromium_executable):
    """בקשה שלא נפתרת לעולם נחתכת אחרי FETCH_TIMEOUT_MS, ונדרך טיימר.

    לפני התיקון: אפס טיימרים — השרשרת מתה עד רענון. השרת לא יכול להציל:
    worker של gevent אינו מודד אורך בקשה, ובחיבור half-open שום חבילה לא
    מגיעה ללקוח. ``AbortSignal.timeout`` הוא של הדפדפן ולא ניתן לזיוף, ולכן
    התקרה מקוצרת בעותק ל-300 מ"ש. הדחייה חייבת להיות ``TimeoutError`` —
    נמדד ב-Chromium 141 מול MDN.
    """
    with _chain(chromium_executable, _with_fetch_timeout(_polling_script(), 300), __mode="stall") as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=5000)
        assert _calls(page)[0]["hasSignal"] is True
        assert page.evaluate("window.__abortReason") == "TimeoutError"
        assert _delays(page) == [MIN_POLL_MS], _delays(page)


def test_dropping_the_signal_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי סיגנל — הבקשה תלויה, ואין טיימר גם אחרי הזמן."""
    script = _mutate(_with_fetch_timeout(_polling_script(), 300), SIGNAL_LINE, "")
    with _chain(chromium_executable, script, __mode="stall") as page:
        page.wait_for_timeout(2000)
        assert _calls(page)[0]["hasSignal"] is False
        assert _delays(page) == [], _delays(page)


# --- חפיפה ורצפה ---------------------------------------------------------------

def test_a_focus_during_an_inflight_poll_does_not_start_a_second_one(chromium_executable):
    """בקשה באוויר + visibilitychange = עדיין בקשה אחת.

    בלי הגארד, התשובה שהגיעה אחרונה ניצחה: "אין תזכורות" ישן דרס "יש"
    טרי. הרצפה מאופסת כדי לבודד את הגארד — הרצפה נבדקת בטסט שאחריו.
    """
    script = _mutate(_polling_script(), MIN_LINE, "const MIN_POLL_MS = 0;")
    with _chain(chromium_executable, script, __mode="stall") as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        _focus(page)
        page.wait_for_timeout(300)
        assert len(_calls(page)) == 1, len(_calls(page))


def test_dropping_the_inflight_guard_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי הגארד — הפוקוס שולח בקשה שנייה במקביל."""
    script = _mutate(_mutate(_polling_script(), MIN_LINE, "const MIN_POLL_MS = 0;"), INFLIGHT_GUARD, "")
    with _chain(chromium_executable, script, __mode="stall") as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        _focus(page)
        page.wait_for_function("window.__calls.length >= 2", timeout=8000)
        assert len(_calls(page)) == 2, len(_calls(page))


def test_the_floor_holds_when_the_request_fails(chromium_executable):
    """רשת מנותקת + מעברים בין אפליקציות = בקשה אחת וטיימר אחד, לא שישה.

    שתי שכבות. החותמת נכתבת לפני הבקשה, ולכן הרצפה נמדדת מתחילת הניסיון
    גם כשהוא נכשל — ה-visibilitychange נעצר בכניסה ואינו נוגע בטיימר. ומתחתיה
    שער ה-backoff: גם מי שעובר את הרצפה לא שולח בקשה בזמן ההמתנה. בקוד הישן
    לא הייתה אף שכבה — כשל השאיר את החותמת ב-0, וכל אירוע שלח בקשה: נמדד,
    5 אירועים ו-5 בקשות נוספות.
    """
    with _chain(chromium_executable, _polling_script(), __mode="reject") as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=8000)
        for _ in range(5):
            _focus(page)
        page.wait_for_timeout(300)
        assert len(_calls(page)) == 1, len(_calls(page))
        assert _delays(page) == [MIN_POLL_MS], _delays(page)


def test_stamping_after_the_await_breaks_the_test(chromium_executable):
    """ריצת בקרה: החותמת אחרי ה-await — הרצפה לא מחזיקה, וכל פוקוס דורך טיימר.

    הבקשה עצמה עדיין נחסמת, כי שער ה-backoff הוא שכבה נפרדת. מה שהמוטציה
    חושפת הוא בדיוק מה שהחותמת מונעת: חמש כניסות ל-poll() וחמישה re-arm.
    """
    script = _mutate(
        _polling_script(), STAMP_THEN_FETCH,
        "const out = await run(makeCtx(gen));\n        lastPollAt = Date.now();\n        return out;",
    )
    with _chain(chromium_executable, script, __mode="reject") as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=8000)
        for _ in range(5):
            _focus(page)
        page.wait_for_function("window.__delays.length >= 6", timeout=8000)
        assert len(_calls(page)) == 1, len(_calls(page))
        assert len(_delays(page)) == 6, _delays(page)


# --- שגיאת רשת ו-JSON פגום — לא חצי שעה ----------------------------------------

@pytest.mark.parametrize("mode", ["reject", "bad_json"])
def test_a_network_or_parse_error_retries_soon_not_in_half_an_hour(chromium_executable, mode):
    """"לא הצלחתי לברר" אינו "אין מה לתזמן". לפני התיקון: 30 דקות שקט."""
    with _chain(chromium_executable, _polling_script(), __mode=mode, __status=200, __reply=_summary()) as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=8000)
        assert _delays(page) == [MIN_POLL_MS], _delays(page)


def test_a_catch_that_returns_the_ceiling_breaks_the_test(chromium_executable):
    """ריצת בקרה: ה-catch הישן — התקרה, לא הרצפה."""
    script = _mutate(_polling_script(), CATCH_BACKS_OFF, "} catch(_) { return maxMs; }")
    with _chain(chromium_executable, script, __mode="reject") as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=8000)
        assert _delays(page) == [MAX_POLL_MS], _delays(page)


# --- החלונית: "לא ידוע" אינו "אין" ----------------------------------------------

_DUE = dict(has_due=True, count_due=2)


def _click_bubble_and_read_popover(page):
    bubble = "'.notif-bubble[data-kind=\"reminder\"]'"
    assert page.evaluate(f"!!document.querySelector({bubble})"), "בקרת שפיות: אין בועה ללחוץ עליה"
    page.click(".notif-bubble[data-kind='reminder']")
    page.wait_for_selector(".notif-popover[data-kind='reminder']", timeout=8000)
    return page.evaluate("""() => ({
      title: (document.querySelector('.notif-popover__title') || {}).textContent || '',
      links: document.querySelectorAll('.notif-popover a.reminder-link').length,
      // "בטל התראה" / "בטל התראות" — מוצג, ובאיזה נוסח; וכמה ✕ גלויים.
      cancelAll: (() => {
        const b = document.querySelector('.notif-popover [data-action="dismiss-all"]');
        return b && !b.hidden ? b.textContent : null;
      })(),
      cancelOne: [...document.querySelectorAll('.notif-popover [data-action="dismiss-one"]')].filter((b) => !b.hidden).length,
      close: !!document.querySelector('.notif-popover [data-action="close-ui"]'),
    })""")


@pytest.mark.parametrize(
    "list_failure",
    [{"__listStatus": 500}, {"__listMode": "reject"}, {"__listMode": "bad_json"}],
    ids=["status-500", "network-error", "bad-json"],
)
def test_badge_click_says_unknown_when_the_list_cannot_be_read(chromium_executable, list_failure):
    """הרשימה נכשלה: החלונית אומרת זאת, בלי פריטים ובלי "בטל התראה" או ✕, והבועה נשארת.

    ה-summary אמר שיש תזכורות — זו הסיבה שהבועה קיימת. כשל ברשימה הוא "לא
    ידוע", לא "אפס פתקים", ו"סגור" לא מבטל בועה שהיא נכונה. 500, שגיאת רשת
    ו-JSON פגום עוברים בשלושה מסלולים שונים בקוד (lr.ok, ה-catch, lr.json),
    ולכן שלושתם נמדדים.
    """
    due = _summary(**_DUE)
    with _chain(chromium_executable, _polling_script(), __status=200, __reply=due, **list_failure) as page:
        page.wait_for_function("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')", timeout=8000)
        pop = _click_bubble_and_read_popover(page)
        assert "לא הצלחתי" in pop["title"], pop
        assert pop["links"] == 0 and pop["cancelAll"] is None and pop["cancelOne"] == 0 and pop["close"] is True, pop
        page.click(".notif-popover [data-action='close-ui']")
        page.wait_for_timeout(200)
        assert page.evaluate("!!document.querySelector('.notif-popover[data-kind=\"reminder\"]')") is False
        bubble_left = page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')")
        assert bubble_left is True, "סגור מחק בועה שהיא נכונה"


@contextmanager
def _panel(chromium_executable, script: str, **window_vars):
    """כמו ``_chain``, אבל על מקור http אמיתי.

    לחיצה על פריט בחלונית מנווטת מיד אחרי ה-``ack``, והדף נעלם עם כל מה
    שנרשם ב-``window``. על מקור אמיתי ``sessionStorage`` שורד את הניווט,
    וה-harness מפקיד בו את גוף ה-``ack``. כל בקשת רשת — הדף וגם יעד
    הניווט — נענית מקומית.
    """
    with sync_playwright() as p:
        browser = (
            p.chromium.launch(executable_path=chromium_executable) if chromium_executable else p.chromium.launch()
        )
        try:
            page = browser.new_page()
            page.route("**/*", lambda route: route.fulfill(
                status=200, content_type="text/html; charset=utf-8", body=PAGE_WITH_BUBBLE,
            ))
            page.goto("http://reminders.test/")
            page.evaluate(CHAIN_HARNESS)
            page.evaluate(f"Object.assign(window, {json.dumps(window_vars)});")
            page.evaluate(script)
            yield page
        finally:
            browser.close()


#: המועד שהרשימה נושאת — ``isoformat`` של ערך מודע-אזור, כפי שהשרת כותב.
OCCURRENCE = "2026-09-20T09:00:00+00:00"


def test_clicking_a_panel_item_acks_the_occurrence_it_listed(chromium_executable):
    """WARN-001 בחלונית: הרשימה נושאת ``remind_at``, הקישור נושא אותו, וה-``ack`` מחזיר אותו.

    בלעדיו האישור סגר "איזו שהיא" תזכורת של הפתק — גם כזו שנדרכה מחדש ממכשיר
    אחר בין הרשימה ללחיצה. השרת קושר את האישור למועד.
    """
    listing = {"ok": True, "count": 1, "items": [
        {"note_id": "n1", "file_id": "f1", "preview": "פתק", "remind_at": OCCURRENCE},
    ]}
    with _panel(
        chromium_executable, _polling_script(), __status=200, __reply=_summary(**_DUE), __listReply=listing,
    ) as page:
        page.wait_for_function("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')", timeout=8000)
        pop = _click_bubble_and_read_popover(page)
        assert pop["links"] == 1, pop
        page.click(".notif-popover a.reminder-link")
        page.wait_for_url("**/note/n1", timeout=8000)
        body = page.evaluate("sessionStorage.getItem('__ackBody')")
    assert body is not None, "לא נרשם ack"
    assert json.loads(body) == {"note_id": "n1", "remind_at": OCCURRENCE}, body


def test_a_preview_shows_the_note_text_exactly_as_the_note_holds_it(chromium_executable):
    """התצוגה המקדימה נכנסת ב-``textContent``: ``&amp;`` שבפתק מוצג כ-``&amp;``, ותגית — כטקסט.

    עד אוקטובר 2026 השורה נבנתה ב-``innerHTML`` עם בריחה של ``<`` ו-``>`` בלבד, ולכן הדפדפן
    פענח כל ישות: ``&amp; &lt;div&gt; &quot;`` הוצג כ-``& <div> "``. ומזהה הפתק נכתב לתוך
    התכונה בלי בריחה; היום הוא ``ObjectId`` של 24 תווי הקס ולכן זה לא נוצל, אבל הבנייה בצמתים
    כבר אינה תלויה בזה.
    """
    preview = "&amp; &lt;div&gt; &quot; <b>bold</b>"
    listing = {"ok": True, "count": 1, "items": [
        {"note_id": 'n"1', "file_id": "f1", "preview": preview, "remind_at": OCCURRENCE},
    ]}
    due = _summary(**_DUE)
    with _chain(chromium_executable, _polling_script(), __status=200, __reply=due, __listReply=listing) as page:
        page.wait_for_function("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')", timeout=8000)
        pop = _click_bubble_and_read_popover(page)
        assert pop["links"] == 1, pop
        link = page.evaluate("""() => {
          const a = document.querySelector('.notif-popover a.reminder-link');
          const name = a.querySelector('.reminder-link__name');
          return {name: name.textContent, nameElements: name.children.length, noteId: a.getAttribute('data-note-id'),
                  hiddenInLink: [...a.querySelectorAll('[aria-hidden="true"]')].map((e) => e.textContent),
                  outsideLink: a.parentElement.querySelector('.reminder-item__bullet').textContent};
        }""")
    # בלי "..." קבוע: ``preview`` הוא שם הפתק כשיש לו, והשרת מוסיף "…" רק כשהוא קיצר. השם לבדו בתוך
    # ``.reminder-link__name``; החץ בקישור ו-aria-hidden, והתבליט מחוץ לקישור — הקו התחתון מסמן רק את השם.
    assert link == {
        "name": preview, "nameElements": 0, "noteId": 'n"1', "hiddenInLink": ["←"], "outsideLink": "•",
    }, link


def test_falling_back_to_an_empty_list_breaks_the_test(chromium_executable):
    """ריצת בקרה: ההתנהגות הישנה — 500 מוצג כ"0 פתקים"."""
    old_fallback = "openPopover(target, (lj && lj.ok) ? lj : { items: [], count: 0 });"
    script = _mutate(_polling_script(), POPOVER_UNKNOWN, old_fallback)
    due = _summary(**_DUE)
    with _chain(chromium_executable, script, __status=200, __reply=due, __listStatus=500) as page:
        page.wait_for_function("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')", timeout=8000)
        pop = _click_bubble_and_read_popover(page)
        assert "0 פתקים" in pop["title"], pop


# --- הבועה כמצב אחרון ידוע, ועצירה שמבטלת את הטיימר --------------------------

def test_a_failed_poll_keeps_the_badge_it_cannot_refute(chromium_executable):
    """500 אחרי "יש תזכורות": הבועה נשארת — כשל אינו ראיה שהתזכורות נעלמו.

    לפני התיקון failAndBackOff מחקה את הבועה, ועם ה-backoff המעריכי היא
    נעלמה עד חצי שעה על תקלה חולפת; והחלונית "לא הצלחתי לבדוק" לא הייתה
    נגישה, כי מה שפותח אותה נמחק. רק 401 ו"אין תזכורות" מסירים בועה.
    """
    script = _shrunk(_polling_script(), 1, 40)
    with _chain(chromium_executable, script, __statuses=[200, 500], __reply=_summary(**_DUE), __fireFirst=1) as page:
        page.wait_for_function("window.__calls.length >= 2", timeout=8000)
        page.wait_for_timeout(100)
        assert _delays(page) == [40, 1], _delays(page)
        assert page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is True


def test_removing_the_badge_on_failure_breaks_the_test(chromium_executable):
    """ריצת בקרה: removeDot() בחזרה לענף הכשל — הבועה נמחקת על 500."""
    script = _mutate(
        _shrunk(_polling_script(), 1, 40), FAIL_ON_ERROR_STATUS, "if (!r.ok) { removeDot(); return ctx.fail(r.status); }"
    )
    with _chain(chromium_executable, script, __statuses=[200, 500], __reply=_summary(**_DUE), __fireFirst=1) as page:
        page.wait_for_function("window.__calls.length >= 2", timeout=8000)
        page.wait_for_timeout(100)
        assert page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is False


def test_a_401_on_a_focus_poll_cancels_the_pending_timer(chromium_executable):
    """401 שמגיע בפוקוס, בזמן שטיימר מהדגימה הקודמת תלוי: הטיימר מבוטל.

    לפני התיקון העצירה איפסה רק את הידית, והטיימר התלוי ירה ושלח עוד בקשה.
    הרצפה מאופסת כי הטיימר כאן הוא של 400 מ"ש ולא של 30 דקות.
    """
    script = _shrunk(_polling_script(), 0, 400)
    with _chain(chromium_executable, script, __statuses=[200, 401], __reply=_summary(), __fireFirst=1) as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        page.wait_for_timeout(50)
        _focus(page)
        page.wait_for_function("window.__calls.length >= 2", timeout=8000)
        page.wait_for_timeout(700)
        assert len(_calls(page)) == 2, len(_calls(page))
        assert _delays(page) == [400], _delays(page)


def test_dropping_the_clear_on_stop_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי clearTimeout בעצירה — הטיימר התלוי יורה ושולח בקשה שלישית."""
    script = _mutate(_shrunk(_polling_script(), 0, 400), STOP_CLEARS_TIMER, "      pollTimer = null;\n    }")
    with _chain(chromium_executable, script, __statuses=[200, 401], __reply=_summary(), __fireFirst=1) as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        page.wait_for_timeout(50)
        _focus(page)
        page.wait_for_function("window.__calls.length >= 3", timeout=8000)
        assert len(_calls(page)) == 3, len(_calls(page))


# --- 401 ברשימה: הסשן נגמר, לא "לא ידוע" ---------------------------------------

def test_a_401_on_the_list_says_the_session_ended(chromium_executable):
    """הסשן פג בין הדגימה ללחיצה: החלונית אומרת זאת, הבועה יורדת, והשרשרת נעצרת.

    לפני התיקון 401 ברשימה קיבל את הטיפול הגנרי — "לא הצלחתי לבדוק" ובועה
    שנשארת — בעוד אותו 401 בדגימה מסיר את הבועה ועוצר את השרשרת.
    """
    due = _summary(**_DUE)
    with _chain(chromium_executable, _polling_script(), __status=200, __reply=due, __listStatus=401) as page:
        page.wait_for_function("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')", timeout=8000)
        armed = _delays(page)
        pop = _click_bubble_and_read_popover(page)
        assert "ההתחברות פגה" in pop["title"], pop
        assert pop["links"] == 0 and pop["cancelAll"] is None and pop["cancelOne"] == 0 and pop["close"] is True, pop
        assert page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is False
        page.click(".notif-popover [data-action='close-ui']")
        page.wait_for_timeout(200)
        # השרשרת עצורה: אין טיימר חדש, והפוקוס הבא מנסה מיד ומקבל 401 גם בדגימה.
        page.evaluate("window.__status = 401")
        before = len([c for c in _calls(page) if "/summary" in c["url"]])
        _focus(page)
        page.wait_for_timeout(400)
        after = len([c for c in _calls(page) if "/summary" in c["url"]])
        assert after == before + 1, (before, after)
        assert _delays(page) == armed, _delays(page)


def test_treating_a_list_401_as_unknown_breaks_the_test(chromium_executable):
    """ריצת בקרה: 401 ברשימה במסלול הגנרי — "לא הצלחתי", והבועה נשארת."""
    script = _mutate(_polling_script(), LIST_401_STOPS, "")
    due = _summary(**_DUE)
    with _chain(chromium_executable, script, __status=200, __reply=due, __listStatus=401) as page:
        page.wait_for_function("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')", timeout=8000)
        pop = _click_bubble_and_read_popover(page)
        assert "לא הצלחתי" in pop["title"], pop
        page.click(".notif-popover [data-action='close-ui']")
        page.wait_for_timeout(200)
        assert page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is True


# --- timeout בכל דפדפן, לוג על כל כשל, גוף שאינו תשובה, והלחיצה האחרונה מנצחת ---

def _popover_title(page):
    return page.evaluate("(document.querySelector('.notif-popover__title') || {}).textContent || ''")


def test_a_browser_without_abortsignal_timeout_still_gets_a_timeout(chromium_executable):
    """בלי AbortSignal.timeout הבקשה מקבלת את אותה תקרה מ-AbortController.

    לפני התיקון דפדפן כזה שלח בלי סיגנל: בקשה תקועה השאירה את inFlight דלוק
    לנצח וכל פוקוס נחסם — בעוד שבקוד שלפני הגארד הפוקוס פתח בקשה חדשה.
    הגארד אינו יכול לחיות יותר מהבקשה שהוא שומר. התקרה מקוצרת בעותק; טיימר
    ה-abort הוא setTimeout רגיל, ולכן ה-harness מפעיל אותו.
    """
    script = _with_fetch_timeout(_polling_script(), 300)
    with _chain(chromium_executable, script, setup_js=NO_ABORT_TIMEOUT, __mode="stall", __fireFirst=1) as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        page.wait_for_timeout(1500)
        assert _calls(page)[0]["hasSignal"] is True
        assert page.evaluate("window.__abortReason") == "AbortError"
        assert _delays(page) == [300, MIN_POLL_MS], _delays(page)


def test_disabling_the_abort_fallback_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי ענף ה-AbortController — בלי סיגנל, ובלי טיימר אחרי התקרה."""
    script = _mutate(_with_fetch_timeout(_polling_script(), 300), ABORT_FALLBACK, "} else if (false) {")
    with _chain(chromium_executable, script, setup_js=NO_ABORT_TIMEOUT, __mode="stall", __fireFirst=1) as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        page.wait_for_timeout(1500)
        assert _calls(page)[0]["hasSignal"] is False
        assert _delays(page) == [], _delays(page)


def test_every_poll_failure_is_logged(chromium_executable):
    """כשל בדגימה משאיר שורה בקונסול: מספר הכשל, ההמתנה הבאה והסיבה.

    לפני התיקון אפס console.* ב-IIFE מול 14 catch(_): הבועה נעלמה בשקט וגם
    צילום מסך של הקונסול לא אמר למה. הקובץ עצמו כבר רושם console.error
    בארבעה מקומות אחרים — זו הצורה הקיימת.
    """
    sink = []
    with _chain(chromium_executable, _polling_script(), console_sink=sink, __status=500) as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=8000)
    warnings = [text for kind, text in sink if kind == "warning"]
    assert len(warnings) == 1, sink
    assert "(#1)" in warnings[0] and f"retry in {MIN_POLL_MS} ms" in warnings[0] and "500" in warnings[0], warnings


def test_the_401_stop_is_logged(chromium_executable):
    """גם העצירה על 401 נרשמת — אחרת "הפעמון הפסיק לעבוד" בלי שום עקבה."""
    sink = []
    with _chain(chromium_executable, _polling_script(), console_sink=sink, __status=401) as page:
        page.wait_for_function("window.__calls.length >= 1", timeout=8000)
        page.wait_for_timeout(200)
    warnings = [text for kind, text in sink if kind == "warning"]
    assert len(warnings) == 1 and "401" in warnings[0], sink


def test_dropping_the_failure_log_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי console.warn — אפס אזהרות על 500."""
    sink = []
    script = _mutate(_polling_script(), LOG_ON_FAILURE, "")
    with _chain(chromium_executable, script, console_sink=sink, __status=500) as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=8000)
    assert [text for kind, text in sink if kind == "warning"] == [], sink


def test_a_body_that_is_not_a_summary_is_a_failure(chromium_executable):
    """200 עם גוף שאינו תשובה — {} — הוא "לא ידוע": backoff של דקה, לא שינה של חצי שעה.

    לפני התיקון הבדיקה הייתה ``j.ok === false`` בלבד ו-{} עבר כהצלחה: המונה
    אופס והשרשרת נרדמה 30 דקות, בעוד ההערה מעל השורה קראה לגוף ריק "לא ידוע"
    ומסלול הרשימה כבר בדק ``lj.ok``. השרת אינו מייצר גוף כזה היום.
    """
    with _chain(chromium_executable, _polling_script(), __status=200, __reply={}) as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=8000)
        assert _delays(page) == [MIN_POLL_MS], _delays(page)
        assert page.evaluate("window.__stickyRemindersPoll.backoffUntil > Date.now()") is True


def test_accepting_any_truthy_body_breaks_the_test(chromium_executable):
    """ריצת בקרה: ``j.ok === false`` בלבד — {} נרדם חצי שעה בלי backoff."""
    script = _mutate(
        _polling_script(), BAD_BODY_CHECK, "if (!j || j.ok === false) { return ctx.fail('bad body'); }"
    )
    with _chain(chromium_executable, script, __status=200, __reply={}) as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=8000)
        assert _delays(page) == [MAX_POLL_MS], _delays(page)


def _click_twice_first_stalls(page):
    """לחיצה ראשונה שנתקעת, ואז לחיצה שנייה שמחזירה רשימה של פריט אחד."""
    page.click(".notif-bubble[data-kind='reminder']")
    page.wait_for_timeout(100)
    page.evaluate(
        "window.__listMode = 'status'; "
        "window.__listReply = {ok: true, count: 1, items: [{note_id: 'n1', file_id: 'f1', preview: 'שלום'}]};"
    )
    page.click(".notif-bubble[data-kind='reminder']")
    page.wait_for_selector(".notif-popover[data-kind='reminder']", timeout=8000)


def test_a_late_failure_does_not_overwrite_a_list_already_shown(chromium_executable):
    """לחיצה ראשונה נתקעת, השנייה מחזירה רשימה; כשהתקרה של הראשונה נגמרת — הרשימה נשארת.

    לפני התיקון הכשל המאוחר של הלחיצה הראשונה החליף רשימה נכונה ב"לא הצלחתי
    לבדוק". הלחיצה האחרונה מנצחת. התקרה מקוצרת בעותק כדי לא להמתין 15 שניות.
    """
    script = _with_fetch_timeout(_polling_script(), 300)
    with _chain(chromium_executable, script, __status=200, __reply=_summary(**_DUE), __listMode="stall") as page:
        page.wait_for_function("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')", timeout=8000)
        _click_twice_first_stalls(page)
        assert "יש לך פתק אחד" in _popover_title(page), _popover_title(page)
        page.wait_for_timeout(800)
        assert "יש לך פתק אחד" in _popover_title(page), _popover_title(page)


def test_letting_every_click_render_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי "האחרונה מנצחת" — הכשל המאוחר דורס את הרשימה."""
    script = _mutate(_with_fetch_timeout(_polling_script(), 300), LATEST_CLICK, "const gen = listGen;")
    with _chain(chromium_executable, script, __status=200, __reply=_summary(**_DUE), __listMode="stall") as page:
        page.wait_for_function("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')", timeout=8000)
        _click_twice_first_stalls(page)
        assert "יש לך פתק אחד" in _popover_title(page), _popover_title(page)
        page.wait_for_timeout(800)
        assert "לא הצלחתי" in _popover_title(page), _popover_title(page)


def test_ignoring_a_thrown_list_error_breaks_the_test(chromium_executable):
    """ריצת בקרה: catch שבולע (``/* ignore */``, כמו ב-main לפני #3438) — שגיאת רשת ברשימה
    לא פותחת חלונית בכלל, ולכן המקרה network-error של הטסט הראשי נופל."""
    script = _mutate(_polling_script(), LIST_CATCH_REPORTS, "          /* ignore */")
    due = _summary(**_DUE)
    with _chain(chromium_executable, script, __status=200, __reply=due, __listMode="reject") as page:
        page.wait_for_function("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')", timeout=8000)
        page.click(".notif-bubble[data-kind='reminder']")
        page.wait_for_timeout(500)
        assert page.evaluate("!!document.querySelector('.notif-popover[data-kind=\"reminder\"]')") is False


# --- 429, ותשובה שחוזרת אחרי שהשרשרת נעצרה ---------------------------------------


def test_a_429_keeps_the_badge_and_is_not_counted_as_a_failure(chromium_executable):
    """429 אחרי "יש תזכורות": הבועה נשארת, החלון נכתב, והמונה לא זז.

    429 אינו כשל ואינו "אין" — השרת נקב בעצמו בהמתנה. לפני התיקון הענף מחק
    את הבועה, בניגוד לכלל שרק "אין" ו-401 מסירים אותה. ה-500 שאחריו הוא
    הכשל הראשון (המתנה של MIN, לא של 2·MIN).
    """
    script = _shrunk(_polling_script(), 1, 40)
    with _chain(
        chromium_executable, script, __statuses=[200, 429, 500], __reply=_summary(**_DUE), __fireFirst=1
    ) as page:
        page.wait_for_function("window.__calls.length >= 2", timeout=8000)
        page.wait_for_timeout(100)
        assert page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is True
        assert page.evaluate("window.__stickyRemindersPoll.backoffUntil > Date.now()") is True
        # חלון ה-429 חוסם את הבקשה הבאה בתוך poll(); מנקים אותו כדי שה-500 יצא בפוקוס.
        page.evaluate("window.__stickyRemindersPoll.backoffUntil = 0")
        _focus(page)
        page.wait_for_function("window.__calls.length >= 3", timeout=8000)
        page.wait_for_timeout(100)
        assert _delays(page) == [40, 40, 1], _delays(page)
        assert page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is True


def test_removing_the_badge_on_429_breaks_the_test(chromium_executable):
    """ריצת בקרה: removeDot() בחזרה לענף ה-429 — הבועה נמחקת."""
    script = _mutate(
        _shrunk(_polling_script(), 1, 40), KEEP_BADGE_ON_429,
        "if (r.status === 429) { removeDot(); return ctx.rateLimited(r, 15 * 60 * 1000); }",
    )
    with _chain(chromium_executable, script, __statuses=[200, 429], __reply=_summary(**_DUE), __fireFirst=1) as page:
        page.wait_for_function("window.__calls.length >= 2", timeout=8000)
        page.wait_for_timeout(100)
        assert page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is False


def _stop_by_list_401_during_a_pending_poll(page, mode):
    """דגימה שנייה שנשארת באוויר (``hold`` או ``stall``), ובינתיים לחיצה על הבועה מקבלת 401.

    מחזיר את רשימת הטיימרים ברגע העצירה — הטענה של הקורא היא שהיא לא גדלה.
    """
    page.wait_for_function("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')", timeout=8000)
    page.evaluate(f"window.__mode = '{mode}'")
    _focus(page)
    page.wait_for_function(
        "window.__calls.filter(c => c.url.indexOf('/summary') !== -1).length >= 2", timeout=8000
    )
    pop = _click_bubble_and_read_popover(page)
    assert "ההתחברות פגה" in pop["title"], pop
    assert page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is False
    return _delays(page)


def test_a_stale_summary_after_a_stop_does_not_revive_the_chain(chromium_executable):
    """דגימה שהייתה באוויר כשלחיצה קיבלה 401: תשובתה המאוחרת נזרקת.

    לפני התיקון "יש תזכורות" שהגיע אחרי "ההתחברות פגה" החזיר את הבועה ודרך
    טיימר — השרשרת קמה לתחייה מתשובה ישנה. ההשוואה אחרי ה-await היא הגבול.
    """
    sink = []
    script = _shrunk(_polling_script(), 1, 40)
    with _chain(
        chromium_executable, script, console_sink=sink, __status=200, __reply=_summary(**_DUE), __listStatus=401
    ) as page:
        armed = _stop_by_list_401_during_a_pending_poll(page, "hold")
        page.evaluate("window.__release()")
        page.wait_for_timeout(300)
        assert page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is False
        assert _delays(page) == armed, (armed, _delays(page))
        title = page.evaluate("(document.querySelector('.notif-popover__title') || {}).textContent || ''")
        assert "ההתחברות פגה" in title, title
        assert [t for _, t in sink if "outlived a stop" in t], sink


def test_dropping_the_generation_bump_breaks_the_test(chromium_executable):
    """ריצת בקרה: העצירה לא מעלה את הדור — התשובה הישנה מחזירה בועה ודורכת טיימר."""
    script = _mutate(_shrunk(_polling_script(), 1, 40), STOP_BUMPS_GEN, "      stopped = true;")
    with _chain(chromium_executable, script, __status=200, __reply=_summary(**_DUE), __listStatus=401) as page:
        armed = _stop_by_list_401_during_a_pending_poll(page, "hold")
        page.evaluate("window.__release()")
        page.wait_for_timeout(300)
        assert page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is True
        assert len(_delays(page)) == len(armed) + 1, (armed, _delays(page))


def test_a_stale_timeout_after_a_stop_is_not_a_failure(chromium_executable):
    """הדגימה שהייתה באוויר נחתכת ב-timeout אחרי העצירה: לא כשל, לא backoff, לא טיימר.

    לפני התיקון ה-TimeoutError המאוחר נכנס ל-failAndBackOff — אזהרת "poll
    failed", חלון backoff, וטיימר שמחיה שרשרת שנעצרה בגלל 401. התקרה מקוצרת
    בעותק ל-300 מ"ש.
    """
    sink = []
    script = _with_fetch_timeout(_shrunk(_polling_script(), 1, 40), 300)
    with _chain(
        chromium_executable, script, console_sink=sink, __status=200, __reply=_summary(**_DUE), __listStatus=401
    ) as page:
        armed = _stop_by_list_401_during_a_pending_poll(page, "stall")
        page.wait_for_function("window.__abortReason === 'TimeoutError'", timeout=5000)
        page.wait_for_timeout(200)
        assert _delays(page) == armed, (armed, _delays(page))
        assert not [t for _, t in sink if "poll failed" in t], sink


def test_dropping_the_generation_bump_breaks_the_timeout_test(chromium_executable):
    """ריצת בקרה: בלי העלאת הדור, ה-timeout המאוחר נספר ככשל ודורך טיימר."""
    sink = []
    script = _mutate(_with_fetch_timeout(_shrunk(_polling_script(), 1, 40), 300), STOP_BUMPS_GEN, "      stopped = true;")
    with _chain(
        chromium_executable, script, console_sink=sink, __status=200, __reply=_summary(**_DUE), __listStatus=401
    ) as page:
        armed = _stop_by_list_401_during_a_pending_poll(page, "stall")
        page.wait_for_function("window.__abortReason === 'TimeoutError'", timeout=5000)
        page.wait_for_timeout(200)
        assert len(_delays(page)) == len(armed) + 1, (armed, _delays(page))
        assert [t for _, t in sink if "poll failed" in t], sink


# --- יש בועה: השרת אומר מתי לחזור, והלקוח מקשיב ---------------------------------


def test_a_due_reminder_uses_the_servers_refresh_interval(chromium_executable):
    """יש בועה והשרת אמר לחזור בעוד חמש דקות: הטיימר הוא חמש דקות, לא התקרה.

    לפני התיקון הענף של "יש בשלה" התעלם מ-next_in_seconds ונרדם לחצי שעה —
    בועה שנוקתה ממכשיר אחר, או מונה שהשתנה, חיכו עד אז.
    """
    reply = _summary(**_DUE, next_in_seconds=300)
    with _chain(chromium_executable, _polling_script(), __status=200, __reply=reply) as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=8000)
        assert _delays(page) == [300 * 1000], _delays(page)
        assert page.evaluate("!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')") is True


def test_ignoring_the_interval_while_a_badge_is_up_breaks_the_test(chromium_executable):
    """ריצת בקרה: הענף חוזר להחזיר את התקרה — הטיימר הוא חצי שעה."""
    script = _mutate(_polling_script(), DUE_USES_SERVER_DELAY, "    return MAX_POLL_MS;")
    reply = _summary(**_DUE, next_in_seconds=300)
    with _chain(chromium_executable, script, __status=200, __reply=reply) as page:
        page.wait_for_function("window.__delays.length >= 1", timeout=8000)
        assert _delays(page) == [MAX_POLL_MS], _delays(page)


# ---------------------------------------------------------------------------
# ביטול התראה מהחלון — "בטל התראה" / "בטל התראות" ו-✕ לכל שורה.
#
# ביטול הוא ``ack`` — אותה פעולה של כניסה לפתק מהרשימה, קשורה ל-``remind_at`` של השורה — אבל מחכים לתשובה.
# הצלחה: השורה יורדת, הכותרת והבועה מתעדכנות, ושואלים את השרת מחדש (``refreshAfterWrite``). כשל: השורה נשארת,
# והחלון אומר שהביטול לא הצליח. ה-ack עובר בתוכנית ``window.__ackPlan`` של ה-harness.
# ---------------------------------------------------------------------------

#: השורות שהמוטציות תופסות בביטול. כולן חייבות להופיע פעם אחת בדיוק בסקריפט.
ACK_GONE_ON_ROUTE_404 = "if (r.status === 404 && body && body.error === 'Not found') { return 'gone'; }"
ONLY_CLOSED_ROWS_DROP = "const closed = targets.filter((li, i) => outcomes[i] === 'acked' || outcomes[i] === 'gone');"
X_DISABLED_WHILE_BUSY = "x.disabled = busy;"
REFRESH_AFTER_CANCEL = "if (closed.length) { chain.refreshAfterWrite(); }"
CLAMP_LEFT = "const left = Math.max(edge, Math.min(wanted, vw - edge - natural.width));"
CAP_HEIGHT = "if (maxHeight !== null) { pop.style.maxHeight = Math.max(0, Math.floor(maxHeight)) + 'px'; }"
BUBBLE_FLOOR = "const next = Math.max(remaining, before - closed);"
#: ב-``visible-poll.js``: הבקשה נזכרת כשניסיון באוויר.
REMEMBER_REFRESH = "        if (inFlight) {\n          refreshRequested = true;\n"
TOP_FLOOR = "if (top < edge) { top = edge; room = vh - 2 * edge; }"
FOCUS_BACK = "(bubble || anchor).focus();"
#: תשובת ack מוצלחת שמוחזקת עד ``window.__releaseAcks()``.
HELD_OK = {"mode": "hold", "status": 200, "body": {"ok": True}}

PANEL_STATE_JS = """() => {
  const p = document.querySelector('.notif-popover[data-kind="reminder"]');
  const bubble = document.querySelector('.notif-bubble[data-kind="reminder"]');
  if (!p) { return {open: false, bubble: bubble ? bubble.textContent : null}; }
  const all = p.querySelector('[data-action="dismiss-all"]');
  const xs = [...p.querySelectorAll('[data-action="dismiss-one"]')];
  return {
    open: true,
    title: p.querySelector('.notif-popover__title').textContent,
    rows: [...p.querySelectorAll('li.reminder-item a.reminder-link')].map((a) => a.getAttribute('data-note-id')),
    cancelAll: all && !all.hidden ? all.textContent : null,
    cancelAllDisabled: all ? all.disabled : null,
    cancelOne: xs.filter((b) => !b.hidden).length,
    cancelOneDisabled: xs.map((b) => b.disabled),
    xLabels: xs.filter((b) => !b.hidden).map((b) => b.getAttribute('aria-label')),
    status: (p.querySelector('.reminder-status') || {}).textContent || '',
    bubble: bubble ? bubble.textContent : null,
  };
}"""

ROWS = "document.querySelectorAll('.notif-popover li.reminder-item').length"
PANEL_CLOSED = "!document.querySelector('.notif-popover[data-kind=\"reminder\"]')"
BUBBLE_UP = "!!document.querySelector('.notif-bubble[data-kind=\"reminder\"]')"


def _listing(n: int) -> dict:
    return {"ok": True, "count": n, "items": [
        {"note_id": f"n{i}", "file_id": f"f{i}", "preview": f"פתק {i}", "remind_at": OCCURRENCE}
        for i in range(1, n + 1)
    ]}


def _state(page):
    return page.evaluate(PANEL_STATE_JS)


def _acks(page):
    return [json.loads(c["body"]) for c in _calls(page) if "/reminders/ack" in c["url"]]


def _summaries(page) -> int:
    return len([c for c in _calls(page) if "/reminders/summary" in c["url"]])


@contextmanager
def _open_panel(chromium_executable, *, rows: int, count_due: int | None = None, script: str | None = None,
                ack_plan: dict | None = None):
    """שרשרת עם בועה של ``count_due``, וחלון פתוח עם ``rows`` שורות. דגימת ה-summary שאחרי הביטול **מוחזקת**
    (``__mode='hold'``), כדי שמה שנמדד הוא מה שהחלון עשה, ולא מה שהשרת ענה אחר כך."""
    due = _summary(has_due=True, count_due=rows if count_due is None else count_due)
    with _chain(
        chromium_executable, script or _polling_script(), __status=200, __reply=due,
        __listReply=_listing(rows), __ackPlan=ack_plan or {},
    ) as page:
        page.wait_for_function(BUBBLE_UP, timeout=8000)
        _click_bubble_and_read_popover(page)
        page.evaluate("window.__mode = 'hold'")
        yield page


def _click_x(page, row: int):
    page.click(f".notif-popover li.reminder-item:nth-child({row}) [data-action='dismiss-one']")


def test_one_note_offers_only_the_single_cancel(chromium_executable):
    """פתק אחד: "בטל התראה" בלבד, בלי ✕ — הם היו עושים אותו דבר (הכרעת המשתמש)."""
    with _open_panel(chromium_executable, rows=1) as page:
        state = _state(page)
    assert state["rows"] == ["n1"], state
    assert state["cancelAll"] == "בטל התראה" and state["cancelOne"] == 0, state
    assert state["title"] == "🔔 יש לך פתק אחד שממתין:", state


def test_several_notes_offer_cancel_all_and_an_x_per_row(chromium_executable):
    """כמה פתקים: "בטל התראות", ו-✕ לכל שורה — עם שם הפתק בשם הנגיש שלו. (שטח הלחיצה של ה-✕ נמדד עם
    ה-CSS האמיתי, ב-``test_the_panel_stays_inside_the_screen_on_both_sides``.)"""
    with _open_panel(chromium_executable, rows=3) as page:
        state = _state(page)
    assert state["cancelAll"] == "בטל התראות" and state["cancelOne"] == 3, state
    assert state["xLabels"] == ["בטל התראה: פתק 1", "בטל התראה: פתק 2", "בטל התראה: פתק 3"], state
    assert state["title"] == "🔔 יש לך 3 פתקים שממתינים:", state


def test_the_x_cancels_only_its_own_row_and_stays_on_the_page(chromium_executable):
    """✕ על השורה האמצעית: ack אחד — שלה, עם המועד שלה — השורה יורדת, המונים יורדים, ושואלים את השרת מחדש."""
    with _open_panel(chromium_executable, rows=3) as page:
        before = _summaries(page)
        _click_x(page, 2)
        page.wait_for_function(f"{ROWS} === 2", timeout=8000)
        state = _state(page)
        assert _acks(page) == [{"note_id": "n2", "remind_at": OCCURRENCE}], _acks(page)
        assert state["rows"] == ["n1", "n3"] and state["status"] == "", state
        assert state["title"] == "🔔 יש לך 2 פתקים שממתינים:" and state["bubble"] == "2", state
        assert state["cancelAll"] == "בטל התראות" and state["cancelOne"] == 2, state
        page.wait_for_function(f"window.__calls.filter((c) => c.url.indexOf('/reminders/summary') !== -1).length > {before}",
                               timeout=8000)
        assert page.evaluate("location.href") == "about:blank", "✕ ניווט לפתק"


def test_cancelling_down_to_one_note_switches_to_the_single_cancel(chromium_executable):
    """שני פתקים ← ✕ על אחד ← נשאר פתק אחד: ה-✕ יורד והכפתור הוא "בטל התראה". ולחיצה עליו — החלון נסגר
    והבועה יורדת."""
    with _open_panel(chromium_executable, rows=2) as page:
        _click_x(page, 1)
        page.wait_for_function(f"{ROWS} === 1", timeout=8000)
        state = _state(page)
        assert state["rows"] == ["n2"] and state["cancelOne"] == 0 and state["cancelAll"] == "בטל התראה", state
        assert state["title"] == "🔔 יש לך פתק אחד שממתין:" and state["bubble"] == "1", state
        page.click(".notif-popover [data-action='dismiss-all']")
        page.wait_for_function(PANEL_CLOSED, timeout=8000)
        assert page.evaluate(BUBBLE_UP) is False
        assert [a["note_id"] for a in _acks(page)] == ["n1", "n2"], _acks(page)


def test_cancel_all_cancels_every_shown_row_and_closes(chromium_executable):
    """"בטל התראות": ack לכל שורה שמוצגת — כל אחת עם המועד שלה — החלון נסגר, הבועה יורדת, ושואלים את השרת."""
    with _open_panel(chromium_executable, rows=3) as page:
        before = _summaries(page)
        page.click(".notif-popover [data-action='dismiss-all']")
        page.wait_for_function(PANEL_CLOSED, timeout=8000)
        assert page.evaluate(BUBBLE_UP) is False
        acks = _acks(page)
        assert sorted(a["note_id"] for a in acks) == ["n1", "n2", "n3"], acks
        assert all(a["remind_at"] == OCCURRENCE for a in acks), acks
        page.wait_for_function(f"window.__calls.filter((c) => c.url.indexOf('/reminders/summary') !== -1).length > {before}",
                               timeout=8000)


def test_the_badge_keeps_the_reminders_the_panel_did_not_list(chromium_executable):
    """הבועה אמרה 25 והחלון הציג 3 (התקרה של הרשימה): אחרי ביטול שלושתם הבועה אומרת 22 ולא יורדת —
    "החלון התרוקן" אינו "אין תזכורות"."""
    with _open_panel(chromium_executable, rows=3, count_due=25) as page:
        page.click(".notif-popover [data-action='dismiss-all']")
        page.wait_for_function(PANEL_CLOSED, timeout=8000)
        assert _state(page)["bubble"] == "22"


def test_lowering_the_badge_below_the_rows_shown_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי הרצפה של השורות שבחלון — הבועה אמרה 1 והחלון 3, וביטול שורה אחת מוריד את הבועה."""
    script = _mutate(_polling_script(), BUBBLE_FLOOR, "const next = before - closed;")
    with _open_panel(chromium_executable, rows=3, count_due=1, script=script) as page:
        _click_x(page, 1)
        page.wait_for_function(f"{ROWS} === 2", timeout=8000)
        assert _state(page)["bubble"] is None


def test_the_badge_never_shows_fewer_than_the_rows_left(chromium_executable):
    """הבועה אמרה 1 והחלון הציג 3 (תזכורות הבשילו בין הדגימה ללחיצה): אחרי ביטול שורה אחת היא אומרת 2."""
    with _open_panel(chromium_executable, rows=3, count_due=1) as page:
        _click_x(page, 1)
        page.wait_for_function(f"{ROWS} === 2", timeout=8000)
        assert _state(page)["bubble"] == "2"


_FAILURES = {
    "status-500": {"status": 500, "body": {"ok": False, "error": "Failed"}},
    "status-429": {"status": 429, "body": {"ok": False, "error": "Rate limited"}},
    "network-error": {"mode": "reject"},
    "bad-json": {"status": 200, "mode": "bad_json"},
    "ok-false": {"status": 200, "body": {"ok": False}},
    "404-not-the-route": {"status": 404, "mode": "bad_json"},
    "timeout": {"mode": "stall"},
}


@pytest.mark.parametrize("failure", list(_FAILURES), ids=list(_FAILURES))
def test_a_failed_cancel_keeps_the_row_and_says_so(chromium_executable, failure):
    """כשל אינו "אין": השורה נשארת, החלון אומר שהביטול לא הצליח, הבועה נשארת כמו שהייתה, ולא שואלים את השרת
    מחדש. והכפתורים חוזרים — אפשר לנסות שוב. timeout — תקרת הזמן של השרשרת, מקוצרת בעותק."""
    script = _with_fetch_timeout(_polling_script(), 300)
    with _open_panel(chromium_executable, rows=2, script=script, ack_plan={"*": _FAILURES[failure]}) as page:
        before = _summaries(page)
        _click_x(page, 1)
        page.wait_for_function("(document.querySelector('.reminder-status') || {}).textContent", timeout=8000)
        state = _state(page)
        assert state["rows"] == ["n1", "n2"] and state["bubble"] == "2", state
        assert state["status"] == "הביטול לא הצליח. אפשר לנסות שוב.", state
        assert state["cancelAllDisabled"] is False and state["cancelOneDisabled"] == [False, False], state
        page.wait_for_timeout(150)
        assert _summaries(page) == before


def test_dropping_failed_rows_too_breaks_the_test(chromium_executable):
    """ריצת בקרה: כל שורה שנשלחה יורדת, גם כשהביטול שלה נכשל."""
    script = _mutate(_polling_script(), ONLY_CLOSED_ROWS_DROP, "const closed = targets;")
    with _open_panel(chromium_executable, rows=2, script=script, ack_plan={"*": _FAILURES["status-500"]}) as page:
        _click_x(page, 1)
        page.wait_for_function(f"{ROWS} === 1", timeout=8000)
        assert _state(page)["rows"] == ["n2"]


def test_a_partial_failure_keeps_only_the_failed_row(chromium_executable):
    """"בטל התראות" על שלוש, והאמצעית נכשלה: רק היא נשארת — במצב של פתק אחד — עם הודעה, והבועה על 1."""
    with _open_panel(chromium_executable, rows=3, ack_plan={"n2": _FAILURES["status-500"]}) as page:
        page.click(".notif-popover [data-action='dismiss-all']")
        page.wait_for_function(f"{ROWS} === 1", timeout=8000)
        state = _state(page)
    assert state["rows"] == ["n2"] and state["cancelOne"] == 0 and state["cancelAll"] == "בטל התראה", state
    assert state["status"] == "הביטול לא הצליח. אפשר לנסות שוב." and state["bubble"] == "1", state


def test_a_404_from_the_ack_route_drops_the_row(chromium_executable):
    """404 של ``reminders_ack`` — אין מופע פעיל שנושא את המועד: הוא כבר אושר במקום אחר, נדרך מחדש או בוטל.
    השורה מתארת משהו שכבר אינו ממתין, ולכן היא יורדת, בלי הודעת כשל."""
    plan = {"n1": {"status": 404, "body": {"ok": False, "error": "Not found"}}}
    with _open_panel(chromium_executable, rows=2, ack_plan=plan) as page:
        _click_x(page, 1)
        page.wait_for_function(f"{ROWS} === 1", timeout=8000)
        state = _state(page)
    assert state["rows"] == ["n2"] and state["status"] == "", state


def test_treating_the_routes_404_as_a_failure_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי ענף ה-404 — השורה נשארת עם הודעת כשל, ולחיצה חוזרת לעולם לא תצליח."""
    script = _mutate(_polling_script(), ACK_GONE_ON_ROUTE_404, "")
    plan = {"n1": {"status": 404, "body": {"ok": False, "error": "Not found"}}}
    with _open_panel(chromium_executable, rows=2, script=script, ack_plan=plan) as page:
        _click_x(page, 1)
        page.wait_for_function("(document.querySelector('.reminder-status') || {}).textContent", timeout=8000)
        assert _state(page)["rows"] == ["n1", "n2"]


def test_a_401_on_cancel_says_the_session_ended(chromium_executable):
    """401 בביטול — כמו ברשימה: החלון אומר שההתחברות פגה, הבועה יורדת, והשרשרת נעצרת."""
    plan = {"*": {"status": 401, "body": {"ok": False, "error": "Unauthorized"}}}
    with _open_panel(chromium_executable, rows=2, ack_plan=plan) as page:
        _click_x(page, 1)
        page.wait_for_function("(document.querySelector('.notif-popover__title') || {}).textContent.indexOf('ההתחברות פגה') !== -1",
                               timeout=8000)
        state = _state(page)
        assert state["rows"] == [] and state["cancelAll"] is None and state["bubble"] is None, state
        assert page.evaluate("window.__stickyRemindersPoll.stopped") is True


def test_the_cancel_buttons_are_disabled_while_a_cancel_is_in_flight(chromium_executable):
    """בזמן הבקשה כל כפתורי הביטול מושבתים — לחיצה נוספת אינה שולחת עוד ack — ואחרי התשובה הם חוזרים."""
    with _open_panel(chromium_executable, rows=3, ack_plan={"*": HELD_OK}) as page:
        _click_x(page, 1)
        page.wait_for_function("(window.__heldAcks || []).length === 1", timeout=8000)
        state = _state(page)
        assert state["cancelAllDisabled"] is True and state["cancelOneDisabled"] == [True, True, True], state
        page.evaluate("document.querySelectorAll('[data-action=\"dismiss-one\"]')[1].click()")
        page.evaluate("document.querySelector('[data-action=\"dismiss-all\"]').click()")
        page.wait_for_timeout(100)
        assert len(_acks(page)) == 1, _acks(page)
        page.evaluate("window.__releaseAcks()")
        page.wait_for_function(f"{ROWS} === 2", timeout=8000)
        state = _state(page)
        assert state["cancelAllDisabled"] is False and state["cancelOneDisabled"] == [False, False], state


def test_leaving_the_x_enabled_while_busy_breaks_the_test(chromium_executable):
    """ריצת בקרה: ה-✕ אינו מושבת בזמן הבקשה."""
    script = _mutate(_polling_script(), X_DISABLED_WHILE_BUSY, "x.disabled = false;")
    with _open_panel(chromium_executable, rows=3, script=script, ack_plan={"*": HELD_OK}) as page:
        _click_x(page, 1)
        page.wait_for_function("(window.__heldAcks || []).length === 1", timeout=8000)
        assert _state(page)["cancelOneDisabled"] == [False, False, False]


def test_no_refresh_after_a_cancel_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי הדגימה שאחרי הביטול — אף summary לא יוצא."""
    script = _mutate(_polling_script(), REFRESH_AFTER_CANCEL, "")
    with _open_panel(chromium_executable, rows=3, script=script) as page:
        before = _summaries(page)
        page.click(".notif-popover [data-action='dismiss-all']")
        page.wait_for_function(PANEL_CLOSED, timeout=8000)
        page.wait_for_timeout(200)
        assert _summaries(page) == before


# --- ``refreshAfterWrite``: ניסיון שבאוויר יצא לפני הכתיבה ---------------------------

REFRESH_JS = """async (how) => {
  let calls = 0, release = null;
  const chain = window.VisiblePoll.create({ name: 'refresh-test', minMs: 50, maxMs: 400,
    run: async () => { calls += 1; if (calls === 1) { await new Promise((r) => { release = r; }); } return 400; } });
  chain.start();
  if (how === 'refresh' || how === 'refresh-then-stop') { chain.refreshAfterWrite(); }
  if (how === 'pollNow') { chain.pollNow(); }
  if (how === 'refresh-then-stop') { chain.stop(); }
  release();
  await new Promise((r) => setTimeout(r, 150));
  const out = { calls, stopped: chain.stopped };
  chain.destroy();
  return out;
}"""


def _refresh_run(chromium_executable, how: str, poll_src: str | None = None):
    with sync_playwright() as p:
        browser = (
            p.chromium.launch(executable_path=chromium_executable) if chromium_executable else p.chromium.launch()
        )
        try:
            page = browser.new_page()
            page.set_content(PAGE)
            page.evaluate(poll_src or VISIBLE_POLL.read_text(encoding="utf-8"))
            return page.evaluate(REFRESH_JS, how)
        finally:
            browser.close()


def test_a_write_during_a_poll_in_flight_gets_a_poll_that_starts_after_it(chromium_executable):
    """כתיבה בזמן שניסיון באוויר: הוא יצא לפני הכתיבה, ולכן עוד ניסיון רץ כשהוא נגמר — לא בעוד הטיימר.
    ``pollNow`` באותו מצב נענה בניסיון שבאוויר (החוזה שלו, לחזרה ללשונית), ועצירה אחרי הכתיבה גוברת."""
    assert _refresh_run(chromium_executable, "refresh") == {"calls": 2, "stopped": False}
    assert _refresh_run(chromium_executable, "pollNow") == {"calls": 1, "stopped": False}
    assert _refresh_run(chromium_executable, "refresh-then-stop") == {"calls": 1, "stopped": True}


def test_forgetting_the_refresh_while_in_flight_breaks_the_test(chromium_executable):
    """ריצת בקרה: הבקשה אינה נזכרת — כמו ``pollNow``, ניסיון אחד."""
    src = _mutate(VISIBLE_POLL.read_text(encoding="utf-8"), REMEMBER_REFRESH, "        if (inFlight) {\n")
    assert _refresh_run(chromium_executable, "refresh", src) == {"calls": 1, "stopped": False}


# --- מיקום החלון: בתוך המסך, בשני הצירים --------------------------------------------

def _base_css() -> str:
    from _css_rules import template_css

    return template_css(BASE_TEMPLATE)


def _geometry_page(css: str | None = None) -> str:
    """עמוד RTL עם ה-CSS של ``base.html`` עצמו (או ``css`` — לריצת בקרה), ועוגן "הגדרות" בשמאל ה-navbar — איפה
    שהוא יושב בטאבלט (נמדד בעמוד האמיתי ברוחב 820: 93..151). בלי קבצי הערכות: את היריבים שבהם בודק
    ``tests/test_sticky_reminders_link_color.py``."""
    css = _base_css() if css is None else css
    return (
        '<!doctype html><html dir="rtl" lang="he"><head><meta charset="utf-8">'
        f"<style>{css}</style>"
        # העוגן בתוך מכל ממוקם: ``ensureBubble`` כותב ``position: relative`` על העוגן עצמו, ומיקום ישיר עליו היה
        # נדרס ברגע שהבועה עולה.
        '<style>body{margin:0} .anchor-box{position:absolute;top:30px;left:93px;width:58px}</style>'
        '</head><body><div class="anchor-box"><a class="nav-link" href="/settings">הגדרות</a></div>'
        '<button class="mobile-menu-toggle">תפריט</button></body></html>'
    )


LONG_NAME = "פתק עם שם ארוך מאוד שממשיך וממשיך כדי לבדוק גלישה של השורה בחלון"

POP_BOX_JS = """() => {
  const p = document.querySelector('.notif-popover[data-kind="reminder"]');
  const r = p.getBoundingClientRect();
  const c = p.querySelector('[data-action="close-ui"]').getBoundingClientRect();
  const list = p.querySelector('.reminder-list');
  const x = p.querySelector('[data-action="dismiss-one"]').getBoundingClientRect();
  return {left: r.left, right: r.right, top: r.top, bottom: r.bottom,
          vw: document.documentElement.clientWidth, vh: document.documentElement.clientHeight,
          closeBottom: c.bottom, listScrolls: list.scrollHeight > list.clientHeight, xSize: [x.width, x.height]};
}"""


def _popover_box(chromium_executable, script: str, *, width: int, height: int, rows: int,
                 scroll_to: int | None = None, color_scheme: str = "light", js: str = POP_BOX_JS,
                 css: str | None = None):
    """החלון בעמוד עם ה-CSS של ``base.html``. ``scroll_to`` — גלילת העמוד אחרי הפתיחה (ה-navbar אינו sticky, והעוגן
    עולה מעל המסך); ``js`` — מה נמדד."""
    listing = {"ok": True, "count": rows, "items": [
        {"note_id": f"n{i}", "file_id": "", "preview": LONG_NAME if i % 3 == 0 else f"פתק {i}", "remind_at": OCCURRENCE}
        for i in range(1, rows + 1)
    ]}
    with sync_playwright() as p:
        browser = (
            p.chromium.launch(executable_path=chromium_executable) if chromium_executable else p.chromium.launch()
        )
        try:
            page = browser.new_page(viewport={"width": width, "height": height}, color_scheme=color_scheme)
            page.set_content(_geometry_page(css))
            page.evaluate(CHAIN_HARNESS)
            page.evaluate(f"Object.assign(window, {json.dumps({'__reply': _summary(**_DUE), '__listReply': listing})});")
            page.evaluate(script)
            page.wait_for_function(BUBBLE_UP, timeout=8000)
            # click() של האלמנט ולא של העכבר: כללי ה-body של base.html מציירים שכבות מעל העמוד הריק הזה.
            page.evaluate("document.querySelector(\".notif-bubble[data-kind='reminder']\").click()")
            page.wait_for_selector(".notif-popover[data-kind='reminder']", timeout=8000)
            if scroll_to is not None:
                page.evaluate("(y) => { document.body.style.minHeight = '3000px'; window.scrollTo(0, y); }", scroll_to)
                page.wait_for_function("(y) => window.scrollY === y", arg=scroll_to, timeout=5000)
                # ``scroll`` נורה לפני הפריים הבא; place() רץ מהמאזין.
                page.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")
            return page.evaluate(js)
        finally:
            browser.close()


@pytest.mark.parametrize("width,height", [(820, 1180), (1280, 800), (390, 844)], ids=["tablet", "tablet-landscape", "phone"])
def test_the_panel_stays_inside_the_screen_on_both_sides(chromium_executable, width, height):
    """העוגן בשמאל ה-navbar ב-RTL, והחלון נמתח ממנו שמאלה: הוא נתחם לשני קצוות המסך, במרווח 8.

    עד דצמבר 2026 ענף ה-RTL קבע ``right`` לפי העוגן בלי תחימה, ובעמוד האמיתי ברוחב 820 הקצה השמאלי
    היה ב-‎-46px — הכותרת, שם הפתק ו"סגור" נחתכו. ושטח הלחיצה של ה-✕ — 44×44, לטאבלט."""
    box = _popover_box(chromium_executable, _polling_script(), width=width, height=height, rows=3)
    assert box["left"] >= 8 - 0.5 and box["right"] <= box["vw"] - 8 + 0.5, box
    assert box["xSize"] == [44, 44], box


def test_placing_without_the_clamp_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי התחימה — החלון יוצא משמאל."""
    script = _mutate(_polling_script(), CLAMP_LEFT, "const left = wanted;")
    box = _popover_box(chromium_executable, script, width=820, height=1180, rows=3)
    assert box["left"] < 0, box


def test_a_long_list_scrolls_inside_the_screen_with_close_visible(chromium_executable):
    """עשרים פתקים בטאבלט לרוחב: החלון אינו יורד מתחתית המסך — הרשימה נגללת, ו"סגור" במסך.

    עד דצמבר 2026 החלון נצמד לראש המסך וגלש מתחתיתו — בעמוד האמיתי, 169px מתחת לקצה."""
    box = _popover_box(chromium_executable, _polling_script(), width=1280, height=800, rows=20)
    assert box["bottom"] <= box["vh"] - 8 + 0.5 and box["closeBottom"] <= box["vh"], box
    assert box["listScrolls"] is True, box


def test_placing_without_the_height_cap_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי max-height — החלון גולש מתחתית המסך."""
    script = _mutate(_polling_script(), CAP_HEIGHT, "")
    box = _popover_box(chromium_executable, script, width=1280, height=800, rows=20)
    assert box["bottom"] > box["vh"], box


def test_scrolling_the_page_keeps_the_panel_inside_the_screen(chromium_executable):
    """ה-navbar אינו sticky: גלילה של העמוד כשהחלון פתוח מעלה את העוגן מעל המסך. החלון לא עולה איתו — הוא נעצר
    בקצה העליון, והגובה נמדד משם: הכותרת במסך, הרשימה נגללת, ו"סגור" במסך."""
    box = _popover_box(chromium_executable, _polling_script(), width=1280, height=800, rows=20, scroll_to=400)
    assert box["top"] >= 8 - 0.5 and box["bottom"] <= box["vh"] - 8 + 0.5, box
    assert box["closeBottom"] <= box["vh"] and box["listScrolls"] is True, box


def test_following_the_anchor_off_the_screen_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי הרצפה העליונה — החלון עולה עם העוגן, והכותרת מעל המסך."""
    script = _mutate(_polling_script(), TOP_FLOOR, "")
    box = _popover_box(chromium_executable, script, width=1280, height=800, rows=20, scroll_to=400)
    assert box["top"] < 0, box


# --- הצבעים, כמו שהדפדפן מחשב אותם: ה-``@media`` של prefers-color-scheme והסדר בין הכללים ---------------

COLORS_JS = """() => {
  const p = document.querySelector('.notif-popover[data-kind="reminder"]');
  const cs = (e) => getComputedStyle(e);
  return {bg: cs(p).backgroundColor, text: cs(p).color,
          button: cs(p.querySelector('[data-action="dismiss-all"]')).color,
          link: cs(p.querySelector('a.reminder-link')).color,
          name: cs(p.querySelector('.reminder-link__name')).textDecorationLine};
}"""

#: כלל הכהה של הכפתור המשני — ב-``@media (prefers-color-scheme: dark)`` אחרי הכלל הבהיר, באותה ספציפיות.
DARK_SECONDARY = (
    '.notif-popover[data-kind="reminder"] .btn.btn-secondary { color: #f5f5f5; '
    'border-color: rgba(148, 163, 184, 0.35); }'
)


@pytest.mark.parametrize(
    "scheme,bg,text",
    [("light", "rgb(255, 255, 255)", "rgb(31, 41, 51)"), ("dark", "rgb(42, 42, 58)", "rgb(245, 245, 245)")],
)
def test_the_secondary_button_and_the_links_take_the_panels_colours(chromium_executable, scheme, bg, text):
    """בשני הרקעים של החלון — "בטל התראות" והקישורים בצבע הטקסט של החלון, והשם עם קו תחתון.

    הבדיקה הטקסטואלית (``test_sticky_reminders_link_color.py``) אינה רואה ``@media``, וכללי הכהה כאן גוברים רק
    בזכות הסדר — הם באותה ספציפיות כמו הבהירים. נמדד בפיתוח: כשהם נכתבו לפני הבהירים, הכפתור בחלון הכהה יצא
    כהה על כהה."""
    colours = _popover_box(chromium_executable, _polling_script(), width=820, height=1180, rows=3,
                           color_scheme=scheme, js=COLORS_JS)
    assert colours == {"bg": bg, "text": text, "button": text, "link": text, "name": "underline"}, colours


def test_losing_the_dark_button_rule_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי כלל הכהה (כמו כשהוא נכתב לפני הבהיר) — הכפתור בחלון הכהה בצבע של הבהיר."""
    css = _mutate(_base_css(), DARK_SECONDARY, "")
    colours = _popover_box(chromium_executable, _polling_script(), width=820, height=1180, rows=3,
                           color_scheme="dark", js=COLORS_JS, css=css)
    assert colours["button"] == "rgb(31, 41, 51)", colours


# --- הפוקוס אחרי ביטול שסוגר את החלון -------------------------------------------------------------

ACTIVE_JS = """() => {
  const a = document.activeElement;
  if (!a) { return null; }
  if (a.matches('.notif-bubble[data-kind="reminder"]')) { return 'bubble'; }
  if (a.matches('.nav-link[href="/settings"]')) { return 'anchor'; }
  return a.className || a.tagName;
}"""


@pytest.mark.parametrize("count_due,expected", [(3, "bubble"), (1, "anchor")], ids=["badge-stays", "badge-goes"])
def test_cancelling_the_last_row_by_keyboard_returns_focus(chromium_executable, count_due, expected):
    """מקלדת: "בטל התראה" על השורה האחרונה סוגר את החלון יחד עם הכפתור שבפוקוס. הפוקוס חוזר לבועה, ואם היא ירדה —
    לעוגן שלה; בלי זה הוא נשאר על ה-body, וה-Tab הבא מתחיל מראש העמוד."""
    with _open_panel(chromium_executable, rows=1, count_due=count_due) as page:
        page.focus(".notif-popover [data-action='dismiss-all']")
        page.keyboard.press("Enter")
        page.wait_for_function(PANEL_CLOSED, timeout=8000)
        assert page.evaluate(ACTIVE_JS) == expected


def test_dropping_the_focus_return_breaks_the_test(chromium_executable):
    """ריצת בקרה: בלי ההחזרה — הפוקוס על ה-body."""
    script = _mutate(_polling_script(), FOCUS_BACK, "")
    with _open_panel(chromium_executable, rows=1, count_due=1, script=script) as page:
        page.focus(".notif-popover [data-action='dismiss-all']")
        page.keyboard.press("Enter")
        page.wait_for_function(PANEL_CLOSED, timeout=8000)
        assert page.evaluate(ACTIVE_JS) == "BODY"


def test_focus_the_user_moved_during_the_cancel_stays_there(chromium_executable):
    """המשתמש העביר את הפוקוס בזמן הבקשה: כשהיא חוזרת והחלון נסגר, הפוקוס לא נלקח ממנו."""
    with _open_panel(chromium_executable, rows=1, count_due=1, ack_plan={"*": HELD_OK}) as page:
        page.focus(".notif-popover [data-action='dismiss-all']")
        page.keyboard.press("Enter")
        page.wait_for_function("(window.__heldAcks || []).length === 1", timeout=8000)
        page.focus(".mobile-menu-toggle")
        page.evaluate("window.__releaseAcks()")
        page.wait_for_function(PANEL_CLOSED, timeout=8000)
        assert page.evaluate(ACTIVE_JS) == "mobile-menu-toggle"
