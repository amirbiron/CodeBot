"""תזכורת גלויה בפתק — ⏰ בתפריט ⋮, והמועד ו"בטל" בחלון התזכורת — בכרומיום אמיתי, דרך הממשק.

**למה דפדפן.** המצב, הסדר בין התשובות והפורמט ננעלים ב-``tests/sticky-notes-target.test.js``, ב-node; החוזה של השרת —
``GET``/``POST``/``DELETE`` של ``/note/<id>/reminder`` — ב-``tests/test_sticky_note_reminders.py``. כאן מה שרק דפדפן עונה
עליו: חלון התזכורת נבנה ב-``innerHTML``, ולכן המבנה שלו קיים רק אחרי שדפדפן מפרסר אותו; **המיקום** של המועד בכותרת —
התאריך מימין לשעה, "בטל" צמוד לתאריך ולא ל-×, ושום דבר אינו עולה על ה-× (הכרעות המשתמש); ש-``hidden`` באמת מסתיר את
האזור למרות ה-``display:flex`` שלו; ה-``confirm`` לפני ביטול; והמיקוד אחרי שהמועד יורד.

**המחרוזת של השרת.** המועד שהעמוד מקבל נבנה ב-``_iso_utc_ms`` של הראוט עצמו, ולכן כרומיום מפענח כאן בדיוק את מה שהשרת
שולח. **אזור הזמן של הדפדפן** נקבע ל-``Asia/Jerusalem`` (``timezone_id``): המועד מוצג לפיו (הכרעת המשתמש), ובדצמבר
ההיסט שם הוא שעתיים — כך ``07:12Z`` הוא ``9:12``.

**העמוד.** העמוד הסינתטי של ``tests/test_sticky_note_search_browser.py`` — ה-CSS וה-JS מהדיסק, ו-``fetch`` מדומה; כאן
נוספת לו תשובה לנתיב התזכורת (``REMINDER_FETCH_JS``), שמחזיקה מצב אחד כמו המסד: קביעה מציבה, ביטול מוחק.

**מה לא נבדק כאן:** טאבלט או טלפון אמיתיים — אמולציה של כרומיום. ולא ספארי: הפורמט נבחר כך שלא יהיה תלוי במנוע
(שלוש ספרות אחרי הנקודה, ECMA-262), ולא כי נמדד בספארי.

מדולג כשאין Chromium.
"""

from __future__ import annotations

import datetime as dt

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

# **העזרים והפיקסצ'רים של העמוד הסינתטי, ולא עותק שלהם** — כמו ב-``tests/test_sticky_note_menu_browser.py``.
from test_sticky_note_search_browser import NotePage, browser, note, playwright_instance  # noqa: E402,F401

from webapp.sticky_notes_api import _iso_utc_ms  # noqa: E402

NID = "a1b2c3d4e5f60718293a4b5c"
TZ = {"timezone_id": "Asia/Jerusalem"}
TABLET = (1024, 1366)
PHONE = (390, 844)
NARROW_PHONE = (360, 740)
TOUCH = {"is_mobile": True, "has_touch": True}

#: ``fetch`` לנתיב התזכורת, מעל המדומה של העמוד. מצב אחד (``window.__reminder``), כמו המסד: ``GET`` קורא אותו, ``POST``
#: מציב מועד בעוד שעה, ``DELETE`` מוחק. כל קריאה נרשמת ב-``window.__reminderCalls``. ``window.__holdWrites`` עוצר כל
#: כתיבה עד ``window.__releaseWrites()`` — כתיבה שעוד בדרך. ``window.__noReadBack`` — תשובת קביעה בלי ``reminder`` (הקריאה
#: החוזרת בשרת נכשלה), ו-``window.__failReads`` — כל ``GET`` עונה 500.
REMINDER_FETCH_JS = """(initial) => {
  window.__reminder = initial;
  window.__reminderCalls = [];
  window.__holdWrites = false;
  window.__noReadBack = false;
  window.__failReads = false;
  const held = [];
  window.__releaseWrites = () => { held.splice(0).forEach((go) => go()); };
  const base = window.fetch;
  const resp = (obj) => ({ ok: true, status: 200, json: async () => obj });
  window.fetch = async (url, opts) => {
    const u = String(url); const method = (opts && opts.method) || 'GET';
    if (!/\\/note\\/[^/]+\\/reminder$/.test(u)) return base(url, opts);
    window.__reminderCalls.push(method);
    if (method !== 'GET' && window.__holdWrites) await new Promise((go) => { held.push(go); });
    if (method === 'GET' && window.__failReads) return { ok: false, status: 500, json: async () => ({ ok: false }) };
    if (method === 'DELETE') { window.__reminder = null; return resp({ ok: true, reminder: null }); }
    if (method === 'POST') {
      const at = new Date(Date.now() + 60 * 60 * 1000).toISOString();
      window.__reminder = { id: 'r1', status: 'pending', remind_at: at, snooze_until: null };
      return resp(window.__noReadBack ? { ok: true, remind_at: at } : { ok: true, remind_at: at, reminder: window.__reminder });
    }
    return resp({ ok: true, reminder: window.__reminder });
  };
}"""

#: המלבנים של הכותרת בחלון התזכורת, הטקסטים, ומה מצויר במרכז "בטל" וה-×.
MODAL_JS = """() => {
  const m = document.querySelector('.sticky-reminder-modal');
  if (!m) return null;
  const el = (sel) => m.querySelector(sel);
  const box = (sel) => { const r = el(sel).getBoundingClientRect();
    return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height,
             text: el(sel).textContent }; };
  const hit = (sel) => { const e = el(sel); const r = e.getBoundingClientRect();
    const h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return h === e || e.contains(h); };
  const when = el('.sticky-reminder-when');
  return { dir: m.getAttribute('dir'), hidden: when.hidden, display: getComputedStyle(when).display,
           title: box('.sticky-reminder-title'), when: box('.sticky-reminder-when'), cancel: box('.sr-cancel'),
           date: box('.sr-when-date'), time: box('.sr-when-time'), close: box('.sticky-reminder-close'),
           card: box('.sticky-reminder-card'), hitCancel: hit('.sr-cancel'), hitClose: hit('.sticky-reminder-close'),
           cancelLabel: el('.sr-cancel').getAttribute('aria-label'), cancelTitle: el('.sr-cancel').title,
           dateDir: el('.sr-when-date').getAttribute('dir'), timeDir: el('.sr-when-time').getAttribute('dir') };
}"""

#: פריט התזכורת בתפריט ⋮ הפתוח — האייקון והשם הנגיש.
ITEM_JS = """(nid) => { const b = document.querySelector(
  `.sticky-note[data-note-id="${nid}"] .sticky-note-menu-item[data-menu-item="reminder"]`);
  return b ? { text: b.textContent, label: b.getAttribute('aria-label'), title: b.title } : null; }"""

FOCUS_JS = "() => document.activeElement ? document.activeElement.className : null"

#: האם מצב התזכורת של הפתק ידוע — תשובה נקלטה (``_adoptReminder``), ולא רק נשלחה.
KNOWN_JS = "(nid) => { const e = window.__mgr.notes.get(nid); return !!e && e.reminder !== undefined; }"
#: המספר של התשובה האחרונה שנקלטה לפתק — עולה עם כל קליטה.
SEQ_JS = "(nid) => window.__mgr.notes.get(nid).reminderSeq || 0"


def _server(when: dt.datetime) -> dict:
    """תזכורת כמו ש-``_reminder_out`` שולח — המועד דרך ``_iso_utc_ms`` של הראוט."""
    return {"id": "r1", "status": "pending", "remind_at": _iso_utc_ms(when), "snooze_until": None}


def _page(browser, reminder, viewport=TABLET, context=None):  # noqa: F811
    np = NotePage(browser, [note(NID, "פתק עם תזכורת", w=320, h=240, x=200, y=200)], viewport=viewport,
                  context_opts={**TZ, **(context or {})})
    np.page.evaluate(REMINDER_FETCH_JS, reminder)
    return np


def _open_menu(np):
    np.page.click(np.sel(NID, ".sticky-note-more"))
    np.page.wait_for_selector(np.sel(NID, ".sticky-note-menu"))


def _wait_item(np, text):
    np.page.wait_for_function(f"(nid) => {{ const r = ({ITEM_JS})(nid); return !!r && r.text === {text!r}; }}", arg=NID)
    return np.page.evaluate(ITEM_JS, NID)


def _open_modal(np):
    np.page.click(np.sel(NID, '.sticky-note-menu-item[data-menu-item="reminder"]'))
    np.page.wait_for_selector(".sticky-reminder-modal")


def _calls(np):
    return np.page.evaluate("() => window.__reminderCalls")


def _assert_header_layout(m, want_date, want_time):
    """מימין לשמאל: הכותרת, "בטל", התאריך, השעה, ×. בשורה אחת, בתוך הכרטיס, ובלי שום חפיפה."""
    assert m["dir"] == "rtl", m
    assert not m["hidden"] and m["display"] == "flex", m
    assert (m["date"]["text"], m["time"]["text"]) == (want_date, want_time), m
    assert m["dateDir"] == "ltr" and m["timeDir"] == "ltr", m
    title, cancel, date, time, close, card = (m[k] for k in ("title", "cancel", "date", "time", "close", "card"))
    assert date["left"] >= time["right"] - 0.5, f"התאריך מימין לשעה: {m}"
    assert cancel["left"] >= date["right"] - 0.5, f'"בטל" מימין לתאריך — צמוד לו ולא ל-×: {m}'
    assert title["left"] >= cancel["right"] - 0.5, f"הכותרת מימין לכל האזור, בלי חפיפה: {m}"
    assert close["right"] <= time["left"] - 4, f"× משמאל לשעה, עם רווח: {m}"
    assert min(b["left"] for b in (title, cancel, date, time, close)) >= card["left"] - 0.5, m
    assert max(b["right"] for b in (title, cancel, date, time, close)) <= card["right"] + 0.5, m
    mid = (title["top"] + title["bottom"]) / 2
    for b in (cancel, date, time, close):
        assert b["top"] <= mid <= b["bottom"], f"בשורה אחת עם הכותרת: {m}"
    assert m["hitCancel"] and m["hitClose"], f'"בטל" וה-× מצוירים ונגישים ללחיצה: {m}'
    assert m["cancelLabel"] == "בטל" and m["cancelTitle"] == "בטל" and cancel["text"] == "🔕", m


@pytest.mark.parametrize("viewport,context", [(TABLET, TOUCH), (PHONE, TOUCH), (NARROW_PHONE, TOUCH), ((1280, 800), None)],
                         ids=["tablet", "phone", "narrow-phone", "desktop"])
@pytest.mark.parametrize("when,want_date,want_time", [
    (dt.datetime(2099, 12, 4, 7, 12, tzinfo=dt.timezone.utc), "4/12/99", "9:12"),
    (dt.datetime(2099, 12, 24, 15, 36, 0, 250000, tzinfo=dt.timezone.utc), "24/12/99", "17:36"),
], ids=["short", "long"])
def test_an_upcoming_reminder_shows_the_alarm_clock_and_its_moment_beside_the_close_button(
        browser, viewport, context, when, want_date, want_time):  # noqa: F811
    np = _page(browser, _server(when), viewport=viewport, context=context)
    try:
        _open_menu(np)
        item = _wait_item(np, "⏰")
        assert item["label"] == "שנה מועד לתזכורת" and item["title"] == "שנה מועד לתזכורת", item
        _open_modal(np)
        np.page.wait_for_selector(".sticky-reminder-when:not([hidden])")
        _assert_header_layout(np.page.evaluate(MODAL_JS), want_date, want_time)
        assert np.errors == [], np.errors
    finally:
        np.close()


def test_the_order_holds_when_the_host_is_left_to_right(browser):  # noqa: F811
    """במסך מלא החלון נתלה באלמנט שבמסך מלא (``_dialogHost``), שיכול להיות LTR. הכיוון מוצהר על החלון עצמו, ולכן
    התאריך נשאר מימין לשעה — בלי ההצהרה, השורה הייתה מתהפכת יחד עם המארח."""
    np = _page(browser, _server(dt.datetime(2099, 12, 4, 7, 12, tzinfo=dt.timezone.utc)))
    try:
        np.page.evaluate("() => { document.documentElement.dir = 'ltr'; }")
        _open_menu(np)
        _wait_item(np, "⏰")
        _open_modal(np)
        np.page.wait_for_selector(".sticky-reminder-when:not([hidden])")
        _assert_header_layout(np.page.evaluate(MODAL_JS), "4/12/99", "9:12")
    finally:
        np.close()


def test_a_reminder_that_is_due_or_absent_shows_the_bell_and_no_moment(browser):  # noqa: F811
    """מועד שעבר — גם בלי אישור — ובלי תזכורת: 🔔 "קבע תזכורת", והאזור מוסתר באמת (``display: none``), למרות
    ה-``display:flex`` של הכלל שלו."""
    # **מחכים שהתשובה נקלטה, ולא רק שהבקשה יצאה:** לפני התשובה המצב "לא ידוע", ו-🔔 והאזור המוסתר הם גם ברירת המחדל —
    # בדיקה שמחכה לבקשה בלבד הייתה עוברת גם כשמועד שעבר מוצג אחר כך כ-⏰. הקליטה נקראת מהרשומה של הפתק: ``reminder``
    # שאינו ``undefined`` (``_adoptReminder``), ו-``reminderSeq`` שעולה עם כל תשובה שנקלטה.
    past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)
    for reminder in (_server(past), None):
        np = _page(browser, reminder)
        try:
            _open_menu(np)
            np.page.wait_for_function(KNOWN_JS, arg=NID)
            item = np.page.evaluate(ITEM_JS, NID)
            assert item["text"] == "🔔" and item["label"] == "קבע תזכורת", item
            seq = np.page.evaluate(SEQ_JS, NID)
            _open_modal(np)
            m = np.page.evaluate(MODAL_JS)
            assert m["hidden"] and m["display"] == "none" and m["when"]["width"] == 0, f"מהמצב הידוע: {m}"
            np.page.wait_for_function(f"([nid, seq]) => ({SEQ_JS})(nid) > seq", arg=[NID, seq])
            m = np.page.evaluate(MODAL_JS)
            assert m["hidden"] and m["display"] == "none", f"ואחרי התשובה לקריאה של החלון: {m}"
        finally:
            np.close()


def test_cancel_asks_first_then_the_moment_goes_and_the_menu_shows_the_bell(browser):  # noqa: F811
    np = _page(browser, _server(dt.datetime(2099, 12, 4, 7, 12, tzinfo=dt.timezone.utc)))
    try:
        _open_menu(np)
        _wait_item(np, "⏰")
        _open_modal(np)
        np.page.wait_for_selector(".sticky-reminder-when:not([hidden])")
        dialogs = []

        def answer(d):
            dialogs.append(d.message)
            d.dismiss() if len(dialogs) == 1 else d.accept()

        np.page.on("dialog", answer)
        np.page.click(".sr-cancel")
        assert dialogs == ["לבטל את התזכורת?"], dialogs
        assert "DELETE" not in _calls(np), "ויתור על האישור — שום בקשה לא יצאה"
        assert not np.page.evaluate(MODAL_JS)["hidden"], "והמועד עדיין מוצג"

        np.page.click(".sr-cancel")
        np.page.wait_for_selector(".sticky-reminder-when[hidden]", state="attached")
        assert dialogs == ["לבטל את התזכורת?"] * 2, dialogs
        assert _calls(np).count("DELETE") == 1, _calls(np)
        assert np.page.evaluate(MODAL_JS) is not None, "החלון נשאר פתוח"
        assert "sr-btn" in (np.page.evaluate(FOCUS_JS) or ""), 'המיקוד עבר לכפתור הקיצור הראשון — "בטל" כבר מוסתר'

        np.page.click(".sticky-reminder-close")
        _open_menu(np)
        item = _wait_item(np, "🔔")
        assert item["label"] == "קבע תזכורת", item
        assert np.errors == [], np.errors
    finally:
        np.close()


def test_one_write_at_a_time_from_the_window(browser):  # noqa: F811
    """קביעה בדרך: קיצור שני, "שמירה" ו"בטל" אינם שולחים כתיבה נוספת — כל כפתורי הכתיבה כבויים — ויוצאת קביעה אחת
    עם הודעה אחת. בלי זה שתי לחיצות מהירות שלחו שתי קביעות, והתשובה שהגיעה אחרונה קבעה מה ⋮ מציג."""
    np = _page(browser, _server(dt.datetime(2099, 12, 4, 7, 12, tzinfo=dt.timezone.utc)))
    try:
        _open_menu(np)
        _wait_item(np, "⏰")
        _open_modal(np)
        np.page.wait_for_selector(".sticky-reminder-when:not([hidden])")
        dialogs = []
        np.page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
        np.page.evaluate("() => { window.__holdWrites = true; }")
        np.page.click('.sr-btn[data-preset="1h"]')
        np.page.wait_for_function("() => window.__reminderCalls.includes('POST')")
        state = np.page.evaluate("""() => { const m = document.querySelector('.sticky-reminder-modal');
            m.querySelector('.sr-btn[data-preset="3h"]').click(); m.querySelector('.sr-save').click();
            m.querySelector('.sr-cancel').click();
            return { calls: window.__reminderCalls.slice(),
                     off: [...m.querySelectorAll('.sr-btn, .sr-save, .sr-cancel')].map((b) => b.disabled) }; }""")
        assert all(state["off"]), state
        assert state["calls"].count("POST") == 1 and "DELETE" not in state["calls"], state
        assert dialogs == [], dialogs
        np.page.evaluate("() => window.__releaseWrites()")
        np.page.wait_for_selector(".sticky-reminder-modal", state="detached")
        assert dialogs == ["✅ התזכורת נשמרה"], dialogs
        assert _calls(np).count("POST") == 1, _calls(np)
        assert np.errors == [], np.errors
    finally:
        np.close()


def test_a_window_reopened_during_a_write_waits_for_it_and_gets_no_stray_alert(browser):  # noqa: F811
    """הנעילה שייכת לפתק ולא לחלון: חלון שנסגר בזמן שקביעה בדרך ונפתח מחדש לאותו פתק מקבל את כפתורי הכתיבה כבויים —
    בלי זה הוא היה שולח קביעה שנייה במקביל לראשונה — והם נדלקים כשהיא נגמרת. והקביעה מהחלון שנסגר אינה מקפיצה "נשמרה"
    מעל החלון החדש ואינה סוגרת אותו; המועד שלה כן מופיע בו."""
    np = _page(browser, _server(dt.datetime(2099, 12, 4, 7, 12, tzinfo=dt.timezone.utc)))
    try:
        _open_menu(np)
        _wait_item(np, "⏰")
        _open_modal(np)
        dialogs = []
        np.page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
        np.page.evaluate("() => { window.__holdWrites = true; }")
        np.page.click('.sr-btn[data-preset="1h"]')
        np.page.wait_for_function("() => window.__reminderCalls.includes('POST')")
        np.page.click(".sticky-reminder-close")
        np.page.wait_for_selector(".sticky-reminder-modal", state="detached")
        _open_menu(np)
        _open_modal(np)
        state = np.page.evaluate("""() => { const m = document.querySelector('.sticky-reminder-modal');
            m.querySelector('.sr-btn[data-preset="3h"]').click();
            return { off: [...m.querySelectorAll('.sr-btn, .sr-save, .sr-cancel')].map((b) => b.disabled),
                     posts: window.__reminderCalls.filter((c) => c === 'POST').length }; }""")
        assert all(state["off"]) and state["posts"] == 1, state
        np.page.evaluate("() => window.__releaseWrites()")
        np.page.wait_for_function(
            "() => [...document.querySelectorAll('.sticky-reminder-modal .sr-btn')].every((b) => !b.disabled)")
        np.page.wait_for_selector(".sticky-reminder-when:not([hidden])")
        assert dialogs == [], dialogs
        assert np.page.evaluate(MODAL_JS) is not None, "החלון החדש נשאר פתוח"
        assert _calls(np).count("POST") == 1, _calls(np)
        assert np.errors == [], np.errors
    finally:
        np.close()


def test_the_window_closes_when_its_note_leaves_the_screen(browser):  # noqa: F811
    """פתק שירד מהמסך — נמחק או עבר מהמשטח, למשל בדגימה או ברשימה מהשרת — סוגר את חלון התזכורת שלו
    (``_removeNoteLocally``): חלון שנשאר היה מציג מועד של פתק שאינו במסך, וכל לחיצה בו הייתה נגמרת ב"הפתק כבר לא קיים"."""
    np = _page(browser, _server(dt.datetime(2099, 12, 4, 7, 12, tzinfo=dt.timezone.utc)))
    try:
        _open_menu(np)
        _wait_item(np, "⏰")
        _open_modal(np)
        np.page.wait_for_selector(".sticky-reminder-when:not([hidden])")
        np.page.evaluate("(nid) => window.__mgr._removeNoteLocally(document.querySelector(`.sticky-note[data-note-id=\"${nid}\"]`))", NID)
        np.page.wait_for_selector(".sticky-reminder-modal", state="detached")
        assert np.page.evaluate("() => window.__mgr._openReminder") is None
        assert np.errors == [], np.errors
    finally:
        np.close()


def test_a_set_whose_read_back_failed_shows_the_alarm_clock_even_when_every_read_fails(browser):  # noqa: F811
    """"אחרי קביעה, הפריט מוצג עם ⏰" (הכרעת המשתמש) — גם כשתשובת הקביעה אינה נושאת ``reminder`` וכל קריאה אחריה
    נכשלת: ⋮ מציג את ``remind_at`` שהשרת דיווח שכתב, ולא את "אין" שהיה ידוע לפני הקביעה."""
    failed_read = "reading the note reminder failed"
    np = _page(browser, None)
    try:
        _open_menu(np)
        np.page.wait_for_function(KNOWN_JS, arg=NID)
        assert np.page.evaluate(ITEM_JS, NID)["text"] == "🔔", "בקרה: ידוע — אין"
        _open_modal(np)
        np.page.evaluate("() => { window.__noReadBack = true; window.__failReads = true; }")
        np.page.on("dialog", lambda d: d.accept())
        with np.page.expect_console_message(lambda m: failed_read in m.text):
            np.page.click('.sr-btn[data-preset="1h"]')
        np.page.wait_for_selector(".sticky-reminder-modal", state="detached")
        with np.page.expect_console_message(lambda m: failed_read in m.text):
            _open_menu(np)
        item = np.page.evaluate(ITEM_JS, NID)
        assert item["text"] == "⏰" and item["label"] == "שנה מועד לתזכורת", item
        assert np.errors == [], np.errors
    finally:
        np.close()


def test_setting_a_reminder_turns_the_bell_into_the_alarm_clock(browser):  # noqa: F811
    np = _page(browser, None)
    try:
        _open_menu(np)
        np.page.wait_for_function("() => window.__reminderCalls.length >= 1")
        _wait_item(np, "🔔")
        _open_modal(np)
        alerts = []
        np.page.on("dialog", lambda d: (alerts.append(d.message), d.accept()))
        np.page.click('.sr-btn[data-preset="1h"]')
        np.page.wait_for_selector(".sticky-reminder-modal", state="detached")
        assert alerts == ["✅ התזכורת נשמרה"], alerts
        assert _calls(np).count("POST") == 1, _calls(np)
        _open_menu(np)
        item = _wait_item(np, "⏰")
        assert item["label"] == "שנה מועד לתזכורת", item
        assert np.errors == [], np.errors
    finally:
        np.close()
