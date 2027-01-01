"""שרשורי התגובות על פתקים — בכרומיום אמיתי, בעמודים האמיתיים, מול השרת האמיתי ומונגו אמיתי.

**מה נבדק, ולמה כך (T1 ב-``TESTING-PATTERNS.md``).** המשתמש נוגע בשרשורים דרך הבועות שמעל
הפתק ודרך החלונית, בשלושה משטחים: לוח, תצוגת Markdown של קובץ, ודפדפן הריפו. לכן כל פעולה
כאן נעשית דרך הממשק — לחיצה, הקלדה, מקש — מול הוובאפ האמיתי (``admin_live_server``) ומונגו
אמיתי (``wired_mongo``), ובסוף כל פעולה המסד נקרא ישירות: מה שנשמר, ולא מה שהממשק אמר. אין
כאן דמה של ה-API: דמה הייתה בודקת את עצמה, וכל פער בינה לבין השרת היה נשאר בלתי נראה.

**מה כן מוזרק, ורק בנקודה אחת כל פעם** (``page.route`` על בקשה אחת): כשל רשת, בקשה שנתקעת,
ורשימת פתקים שחזרה בלי תקצירי השרשורים (``threads_unavailable``) — התשובה האמיתית מהשרת, עם
שדה אחד ששונה. ובדפדפן הריפו ה-API של הריפו עצמו מזויף, כמו ב-``tests/test_repo_notes_browser.py``
— הפתקים והשרשורים שם עוברים לשרת האמיתי.

**השרשורים נזרעים דרך ``note_threads``** — המקום היחיד שכותב לאוסף, כמו ש-MCP כותב תגובה של
סוכן. כך "סוכן ענה בינתיים" או "השרשור נסגר מאחורי הגב של הממשק" הם מצבים אמיתיים של המסד, ולא
תשובה מפוברקת.

**הערכים מהעיצוב** (``NoteThreads.html`` ב-Ck, "לוח ערכים למפתח" ומצבים 1–10), ולא מה-CSS: מה
שנבדק הוא שהעמוד נראה כמו העיצוב, ולכן העיצוב הוא המקור. שתי סטיות מכוונות מסומנות במקומן.

**מה לא נבדק כאן:** מכשיר מגע אמיתי, מקלדת IME, ותצוגת התראות push (``tests/test_note_comment_push.py``
ו-``tests/test_sw_snooze_refusal_browser.py``). מדולג כשאין Chromium או מונגו — וב-CI אין
(``docs/testing.rst``).
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit

import pytest
from bson import ObjectId

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import SHOWN_ROWS_JS, STILL_GOING_JS, URL_STATE_JS, WAIT_S, assert_wrapped_from_the_left, poll, shown_rtl, top_note_in_overlap

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import Error as PlaywrightError  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

import note_threads as nt  # noqa: E402

#: המשתמש של ``admin_live_server``. ב-session שלו אין ``first_name``, ולכן השם שמוצג ליד
#: התגובות שלו הוא ``_THREAD_USER_FALLBACK_NAME`` ("אני"), וראשי התיבות "אנ".
USER_ID = 1
ME, ME_INITIALS = "אני", "אנ"

DESKTOP = {"width": 1280, "height": 800}
#: צפיפות הפיקסלים של הטאבלט שהמשתמש עובד עליו — כמו ``open_admin_page``. משנה מדידות: כרומיום
#: מעגל עובי גבול לפיקסל שלם של המכשיר, ולכן 1.5px נמדד 1.5 רק כשיש שני פיקסלים לכל פיקסל CSS.
DPR = 2

# --- הערכים מהעיצוב ------------------------------------------------------------
#: גווני השרשור לפי המספר, מחזורי: (N − 1) % 3. שרשור שנפתר — אותו גוון, כרומה 0.03.
TONES = ("oklch(0.8 0.1 200)", "oklch(0.8 0.1 70)", "oklch(0.8 0.1 300)")
RESOLVED_TONES = ("oklch(0.8 0.03 200)", "oklch(0.8 0.03 70)", "oklch(0.8 0.03 300)")
WAITING_RED = "rgb(255, 93, 79)"     # #ff5d4f
PAPER = "rgb(252, 251, 248)"         # #fcfbf8 — נייר החלונית, וגם הטבעת של בועה פעילה
INK = "rgb(36, 49, 79)"              # #24314f
MUTED = "rgb(91, 104, 133)"          # #5b6885 — שם שרשור שנפתר
CHIP_BG = "rgb(230, 233, 239)"       # #e6e9ef — "+N"
PRESSED_BG = "rgba(43, 63, 106, 0.12)"
#: רקע תגובה ועיגול לפי הכותב. ``agent`` — סוכן שאין לו גוון בעיצוב: אפור ניטרלי, באותה
#: בהירות (סטייה מכוונת, מאושרת בתוכנית: העיצוב לא הגדיר לו צבע).
AUTHOR_BG = {"user": "oklch(0.965 0.035 85)", "cc": "oklch(0.95 0.03 245)",
             "claude": "oklch(0.95 0.03 265)", "gemini": "oklch(0.95 0.03 225)", "agent": "oklch(0.95 0 0)"}
AVATAR_BG = {"user": "oklch(0.55 0.11 60)", "cc": "oklch(0.5 0.1 245)", "claude": "oklch(0.5 0.1 265)",
             "gemini": "oklch(0.5 0.1 225)", "agent": "oklch(0.5 0 0)"}
PILL_W, PILL_H, PILL_RADIUS = 36, 26, "13px"
PITCH = 44            # בועה 36 וריווח 8 — וזה גם שטח הלחיצה
#: 14px מקצה הפתק. **נמדד מהקופסה הפנימית** (בתוך הגבול של 1px): לפתק בעיצוב אין גבול.
EDGE = 14
STICK_W, STICK_H, ANCHOR = 2, 10, 7
ZONE = 44             # שטח הלחיצה לגובה, וגם "פחות מ-44px מהקצה העליון"
PANEL_W, PANEL_NARROW_W, NARROW_BELOW = 360, 280, 376
PANEL_TOP, PANEL_SIDE = 10, 8
COMMENT_CAP = nt.MAX_COMMENT_CHARS   # התקרה של השרת, בנקודות קוד — המונה מציג אותה
#: שוליים מקצה המסך — ``NOTE_EDGE_GAP`` ב-``sticky-notes.js``, אותו מרווח שהפתקים נצמדים אליו.
SCREEN_GAP = 12

#: הכותבים, כמו שה-MCP בונה אותם (``client`` מהחיבור).
CC = nt.agent_author(client="claude-code", working_on="תיקון כיוון קוד")
CLAUDE = nt.agent_author(client="Anthropic/ClaudeAI", working_on="סקירת קוד")
GEMINI = nt.agent_author(client="Gemini", working_on="בדיקת נגישות")
CURSOR = nt.agent_author(client="Cursor", working_on="בדיקה")       # לקוח שאינו בטבלה — בשמו
NAMELESS = nt.agent_author(client=None, working_on="בדיקה")         # חיבור בלי שם — "סוכן"
USER = nt.user_author()

#: התגובה הארוכה מהעיצוב (מצב 4) — 448 תווים, נחתכת ב-6 שורות.
LONG_TEXT = (
    'מצאתי את המקור: גוף הפתק מקבל dir="rtl" ברמת הקונטיינר, והירושה עוברת גם לבלוקי קוד. הוספתי '
    'dir="ltr" ל-pre ול-code, ושמרתי יישור לימין לטקסט הרגיל. בדקתי על שלושה פתקים עם תוכן מעורב, '
    'כולל שורות שמתחילות במספר ושורות שמתחילות בסוגריים. נשאר מקרה אחד: קוד inline בתוך משפט עברי '
    'עדיין קופץ לסוף השורה כשהוא אחרון. אפשר לפתור עם unicode-bidi: isolate על code, אבל זה משפיע '
    'גם על תצוגת החיפוש, אז עוד לא נגעתי בזה. השינויים ב-NoteBody.tsx וב-note.css.'
)


# --- הדפדפן והעמוד ----------------------------------------------------------------


@contextlib.contextmanager
def _browser(executable, viewport, *, scrollbars=False):
    """**המקום היחיד שמרים דפדפן בקובץ.** ``--window-size`` כמו האזור, כמו בשאר קובצי הדפדפן."""
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(
                executable_path=executable,
                args=[f"--window-size={viewport['width']},{viewport['height']}"],
                # פסי גלילה גלויים — Playwright מסתיר אותם כברירת מחדל, ובלעדיהם בדיקת
                # הדליפה לא הייתה רואה את הקצה המרובע של הפס.
                ignore_default_args=["--hide-scrollbars"] if scrollbars else None,
            )
        except PlaywrightError as exc:  # pragma: no cover - תלוי בסביבה
            pytest.skip(f"אין Chromium זמין: {exc}")
        try:
            yield browser
        finally:
            browser.close()


#: אין אנימציה שרצה — הפתק נכנס באנימציית קנה מידה (``noteAppear``), ובזמנה כל המלבנים קטנים.
SETTLED_JS = f"() => !document.getAnimations().some({STILL_GOING_JS})"

NOTE_SEL = '.sticky-note[data-note-id="{}"]'

_RECT = ("(el) => { const q = el.getBoundingClientRect(); return {left: q.left, right: q.right, top: q.top,"
         " bottom: q.bottom, width: q.width, height: q.height}; }")

#: שורת הבועות של פתק, כפי שהיא מצוירת.
BUBBLES_JS = """(nid) => {
  const rect = %s;
  const note = document.querySelector(`.sticky-note[data-note-id="${nid}"]`);
  if (!note) return {ok: false, why: 'הפתק אינו בעמוד'};
  const ncs = getComputedStyle(note);
  const r = note.getBoundingClientRect();
  const bw = (s) => parseFloat(ncs[s]) || 0;
  const pad = {left: r.left + bw('borderLeftWidth'), right: r.right - bw('borderRightWidth'),
               top: r.top + bw('borderTopWidth'), bottom: r.bottom - bw('borderBottomWidth')};
  const row = note.querySelector(':scope > .sticky-threads');
  const slots = row ? [...row.children].map((slot) => {
    const b = slot.querySelector('.sticky-thread-bubble');
    const bcs = getComputedStyle(b);
    const w = b.querySelector('.sticky-thread-waiting');
    const wcs = w && getComputedStyle(w);
    const stick = slot.querySelector('.sticky-thread-stick');
    const scs = getComputedStyle(stick);
    return {
      id: b.dataset.threadId,
      text: [...b.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(''),
      label: b.getAttribute('aria-label'), expanded: b.getAttribute('aria-expanded'),
      active: b.classList.contains('is-active'),
      kind: slot.classList.contains('is-chip') ? 'chip' : (slot.classList.contains('is-new') ? 'new' : 'thread'),
      resolved: slot.classList.contains('is-resolved'),
      rect: rect(b), radius: bcs.borderTopLeftRadius, bg: bcs.backgroundColor, color: bcs.color,
      border: `${bcs.borderTopStyle} ${bcs.borderTopWidth} ${bcs.borderTopColor}`,
      shadow: bcs.boxShadow, opacity: getComputedStyle(slot).opacity,
      waiting: w ? {rect: rect(w), bg: wcs.backgroundColor, borderWidth: wcs.borderTopWidth,
                    borderColor: wcs.borderTopColor} : null,
      stick: rect(stick), stickBg: scs.backgroundColor,
      stickBorder: `${scs.borderInlineStartStyle} ${scs.borderInlineStartWidth}`,
      anchor: rect(slot.querySelector('.sticky-thread-anchor')),
      anchorBg: getComputedStyle(slot.querySelector('.sticky-thread-anchor')).backgroundColor,
    };
  }) : [];
  const surface = document.querySelector('.board-surface');
  return {ok: true, note: rect(note), pad, cls: note.className, slots,
          rowShown: !!row && getComputedStyle(row).display !== 'none',
          surfaceBg: surface ? getComputedStyle(surface).backgroundColor : null};
}""" % _RECT

#: החלונית הפתוחה של פתק — ``{open: false}`` כשאין.
PANEL_JS = """(nid) => {
  const rect = %s;
  const note = document.querySelector(`.sticky-note[data-note-id="${nid}"]`);
  const p = note && note.querySelector(':scope > [data-testid="thread-panel"]');
  if (!p) return {open: false};
  const cs = getComputedStyle(p);
  const q = (sel) => p.querySelector(sel);
  const text = (sel) => { const el = q(sel); return el ? el.textContent : null; };
  const shown = (el) => !!el && !el.hidden && getComputedStyle(el).display !== 'none';
  const arrow = q(':scope > .sticky-thread-arrow');
  const input = q('.sticky-thread-composer .sticky-thread-input');
  const ics = getComputedStyle(input);
  const dot = q('.sticky-thread-head .sticky-thread-dot');
  const dcs = getComputedStyle(dot);
  const counter = q('.sticky-thread-counter');
  const err = q('[data-testid="thread-error"]');
  const body = q('.sticky-thread-body');
  return {
    open: true, state: p.dataset.state, narrow: p.classList.contains('is-narrow'),
    busy: p.classList.contains('is-busy'), focused: p.contains(document.activeElement),
    rect: rect(p), bg: cs.backgroundColor, color: cs.color, radius: cs.borderTopLeftRadius,
    border: `${cs.borderTopStyle} ${cs.borderTopWidth} ${cs.borderTopColor}`,
    title: text('.sticky-thread-title'), titleColor: getComputedStyle(q('.sticky-thread-title')).color,
    meta: text('.sticky-thread-meta'),
    dot: {bg: dcs.backgroundColor, border: `${dcs.borderTopStyle} ${dcs.borderTopWidth} ${dcs.borderTopColor}`},
    arrow: shown(arrow) ? rect(arrow) : null,
    status: text('.sticky-thread-status'), hint: text('.sticky-thread-hint'),
    bodyMaxHeight: getComputedStyle(body).maxHeight,
    // "התגובה נמחקה" (``.is-deleted``) — בלי כותב, זמן וגוף; ``COMMENTS_JS`` מתאר אותה.
    comments: [...p.querySelectorAll('.sticky-thread-comment:not(.is-deleted)')].map((c) => {
      const b = c.querySelector('.sticky-thread-comment-body');
      const av = c.querySelector('.sticky-thread-avatar');
      const work = c.querySelector('.sticky-thread-working-on');
      const more = c.querySelector('.sticky-thread-more-text');
      return {tone: c.dataset.authorTone || '', bg: getComputedStyle(c).backgroundColor,
              avatar: av.textContent, avatarBg: getComputedStyle(av).backgroundColor,
              author: c.querySelector('.sticky-thread-author').textContent,
              workingOn: work ? work.textContent : '', time: c.querySelector('.sticky-thread-time').textContent,
              body: b ? b.textContent : null, clamped: !!b && b.classList.contains('is-clamped'),
              bodyHeight: b ? b.getBoundingClientRect().height : null,
              lineHeight: b ? parseFloat(getComputedStyle(b).lineHeight) : null,
              more: more ? more.textContent : null};
    }),
    resolvedLabel: text('.sticky-thread-resolved-label'), resolvedCount: text('.sticky-thread-resolved-count'),
    resolvedExpanded: q('.sticky-thread-resolved-row')
      ? q('.sticky-thread-resolved-row').getAttribute('aria-expanded') : null,
    reopen: q('.sticky-thread-reopen') ? {disabled: q('.sticky-thread-reopen').disabled} : null,
    composer: shown(q('.sticky-thread-composer')),
    input: {value: input.value, placeholder: input.placeholder, readOnly: input.readOnly,
            bg: ics.backgroundColor, color: ics.color,
            border: `${ics.borderTopStyle} ${ics.borderTopWidth} ${ics.borderTopColor}`,
            outline: ics.outlineStyle, shadow: ics.boxShadow,
            height: input.getBoundingClientRect().height, focused: document.activeElement === input},
    counter: {text: counter.textContent, over: counter.classList.contains('is-over'), shown: shown(counter),
              color: getComputedStyle(counter).color},
    buttons: [...p.querySelectorAll('.sticky-thread-actions .sticky-thread-btn')].filter(shown)
      .map((b) => [b.textContent, b.disabled]),
    inputRect: rect(input), actionsRect: rect(q('.sticky-thread-actions')),
    error: shown(err) ? err.textContent : '',
  };
}""" % _RECT

#: מה נמצא בנקודה: מזהה הבועה (או "+N"/"new"), או שם המחלקה של מה שיש שם.
#: נקודה ריקה בלוח — לא פתק, לא שרשור, לא כפתור: "לחיצה בחוץ" שלא מפעילה שום דבר אחר.
EMPTY_POINT_JS = """() => {
  const s = document.querySelector('.board-surface').getBoundingClientRect();
  for (let y = s.bottom - 10; y > s.top + 10; y -= 15) {
    for (let x = s.left + 10; x < s.right - 10; x += 15) {
      const el = document.elementFromPoint(x, y);
      if (el && el.closest('.board-surface') && !el.closest('.sticky-note, a, button, input, textarea')) {
        return {ok: true, x, y};
      }
    }
  }
  return {ok: false};
}"""

HIT_JS = """([x, y]) => {
  const el = document.elementFromPoint(x, y);
  const b = el && el.closest && el.closest('.sticky-thread-bubble');
  return b ? b.dataset.threadId : (el ? (el.className || el.tagName) : null);
}"""

#: התגובות בחלונית הפתוחה, כפי שהן מצוירות: מי, האייקונים (מלבן, מושבת, שם), "הצגת הכול", שאלת
#: "למחוק?" ותיבת העריכה — ``null`` כשאין חלונית.
COMMENTS_JS = """(nid) => {
  const rect = %s;
  const p = document.querySelector(`.sticky-note[data-note-id="${nid}"] > [data-testid="thread-panel"]`);
  if (!p) return null;
  const text = (el) => (el ? el.textContent : null);
  return [...p.querySelectorAll('.sticky-thread-comment')].map((c) => {
    const body = c.querySelector('.sticky-thread-comment-body');
    const foot = c.querySelector('.sticky-thread-comment-foot');
    const more = c.querySelector('.sticky-thread-more-text');
    const edited = c.querySelector('.sticky-thread-edited');
    const confirm = c.querySelector('.sticky-thread-confirm');
    const editor = c.querySelector('.sticky-thread-editor');
    const input = editor && editor.querySelector('textarea');
    return {
      id: c.dataset.commentId, deleted: c.classList.contains('is-deleted'),
      editing: c.classList.contains('is-editing'),
      text: c.classList.contains('is-deleted') ? c.textContent : text(body),
      edited: text(edited), editedTitle: edited ? edited.title : null,
      actions: [...c.querySelectorAll('.sticky-thread-action')].map((b) => ({
        action: b.dataset.action, label: b.getAttribute('aria-label'), title: b.title, disabled: b.disabled,
        rect: rect(b), focused: document.activeElement === b,
      })),
      more: more ? {text: more.textContent, rect: rect(more), inFoot: !!foot && foot.contains(more)} : null,
      body: body ? rect(body) : null, foot: foot ? rect(foot) : null,
      confirm: confirm ? {label: text(confirm.querySelector('.sticky-thread-confirm-label')),
                          buttons: [...confirm.querySelectorAll('button')].map((b) => [b.textContent, b.disabled]),
                          focused: confirm.contains(document.activeElement) ? document.activeElement.textContent : null,
                          rect: rect(confirm)} : null,
      editor: editor ? {value: input.value, counter: text(editor.querySelector('.sticky-thread-counter')),
                        buttons: [...editor.querySelectorAll('button')].map((b) => [b.textContent, b.disabled]),
                        focused: document.activeElement === input,
                        selection: [input.selectionStart, input.selectionEnd]} : null,
    };
  });
}""" % _RECT

#: מה נמצא בנקודה בתוך תגובה: ``<מזהה תגובה>:<פעולה>`` כשזה אייקון, ואחרת המחלקה או התג.
#: מה המשתמש רואה בחלונית ברגע שבדיקה מוותרת — לאבחון בלבד (``_wait_doc``): האם החלונית פתוחה ועסוקה,
#: הודעת השגיאה, האם שאלת "למחוק?" או תיבת עריכה פתוחות, ואיפה הפוקוס.
PANEL_UI_JS = """(nid) => {
  const p = document.querySelector(`.sticky-note[data-note-id="${nid}"] > [data-testid="thread-panel"]`);
  if (!p) return {open: false};
  const err = p.querySelector('[data-testid="thread-error"]');
  const a = document.activeElement;
  return {open: true, busy: p.classList.contains('is-busy'), error: err ? err.textContent : null,
          confirm: !!p.querySelector('.sticky-thread-confirm'),
          editing: !!p.querySelector('.sticky-thread-comment.is-editing'),
          focus: a ? `${a.tagName}.${a.className}` : null};
}"""


ACTION_HIT_JS = """([x, y]) => {
  const el = document.elementFromPoint(x, y);
  const b = el && el.closest && el.closest('.sticky-thread-action');
  if (b) return `${b.closest('.sticky-thread-comment').dataset.commentId}:${b.dataset.action}`;
  if (!el) return null;
  const owner = el.closest && el.closest('.sticky-thread-comment-body');
  return owner ? 'body' : (typeof el.className === 'string' && el.className ? el.className : el.tagName);
}"""


class ThreadsPage:
    """עמוד אמיתי של המשתמש המחובר, עם רישום של כל שגיאת JS שבו."""

    def __init__(self, browser, server, db, viewport, *, local_storage=None, route=None):
        self.server = server
        self.db = db
        self.context = browser.new_context(viewport=viewport, device_scale_factor=DPR, locale="he-IL")
        self.context.add_cookies([{"name": "session", "value": server.session_cookie,
                                   "domain": "127.0.0.1", "path": "/"}])
        if local_storage:
            seed = "".join(
                f"localStorage.setItem({json.dumps(k)},{json.dumps(v)});" for k, v in local_storage.items()
            )
            self.context.add_init_script("try{" + seed + "}catch(e){}")
        self.page = self.context.new_page()
        self._errors: list[str] = []
        self.page.on("pageerror", lambda e: self._errors.append(f"pageerror: {e}"))
        self.page.on("console", self._on_console)
        # תשובת 5xx מהשרת שלנו היא כשל, גם כשהממשק בלע אותה: הקונסול מדווח עליה רק כ-"Failed
        # to load resource", שמסונן למטה — ולכן היא נספרת כאן, מהרשת עצמה.
        self.page.on("response", lambda r: self._errors.append(f"HTTP {r.status}: {r.url}")
                     if r.status >= 500 and urlsplit(r.url).hostname == "127.0.0.1" else None)
        # **עקבת הכתיבות — לאבחון בלבד.** בדיקה שמחכה למסד אחרי לחיצה יודעת רק שהמסד לא הגיע למצב; העקבה
        # אומרת אם הבקשה יצאה מהעמוד, ומה ענה השרת. ``test_deleting_asks_first_grows_from_the_trash_and_removes_what_the_server_removed``
        # נכשל פעם אחת בריצה מקבילה מלאה (4.12.2026): המסד לא השתנה, ולוג השרת לא הראה אף ``DELETE``, ובשלוש-עשרה
        # ריצות אחריו — גם מקבילות ותחת עומס — זה לא חזר, ולכן הסיבה לא נמצאה. מכאן שכשל כזה צריך להביא איתו את הראיה.
        self.writes: list[str] = []
        self.page.on("request", lambda r: self.writes.append(f"→ {r.method} {urlsplit(r.url).path}")
                     if r.method != "GET" and urlsplit(r.url).hostname == "127.0.0.1" else None)
        self.page.on("response", lambda r: self.writes.append(f"← {r.status} {r.request.method} {urlsplit(r.url).path}")
                     if r.request.method != "GET" and urlsplit(r.url).hostname == "127.0.0.1" else None)
        self.page.on("requestfailed", lambda r: self.writes.append(f"✗ {r.method} {urlsplit(r.url).path}: {r.failure}")
                     if r.method != "GET" and urlsplit(r.url).hostname == "127.0.0.1" else None)
        # בקשות לכל מארח אחר נקטעות (גופנים, CDN) — כמו ב-``open_admin_page``. ``route`` של
        # בדיקה, כשיש, מחליט על השאר; הראוט שנרשם אחרון מנצח (``stub_profiler_api``).
        self.page.route("**/*", route or self._local_only)

    @staticmethod
    def _local_only(route):
        if urlsplit(route.request.url).hostname != "127.0.0.1":
            route.abort()
        else:
            route.continue_()

    def _on_console(self, msg):
        """שגיאת קונסול נספרת — חוץ משני דיווחים שהדפדפן עצמו כותב, ולא קוד:

        - "Failed to load resource" — בקשה שנכשלה: מארח חיצוני שנקטע, או 4xx שהבדיקה גרמה לו
          בכוונה (5xx נספר בנפרד, מהרשת).
        - "Refused to load" של משאב **ממארח חיצוני** — ה-CSP של העמוד חוסם אותו גם בייצור (דפדפן
          הריפו מפנה ל-CodeMirror 5 ב-cdnjs; ``tests/test_repo_notes_browser.py``). משאב שלנו
          שנחסם היה נספר: הכתובת שלו היא של השרת הזה.
        """
        if msg.type != "error":
            return
        text = msg.text
        if text.startswith("Failed to load resource"):
            return
        # שני הנוסחים של אותו דיווח: "Refused to load …" בכרומיום הישן, ו-"Loading the script '…' violates the
        # following Content Security Policy directive" בחדש (נמדד בכרומיום של הסביבה הזו ב-4.12.2026: הבדיקה
        # ``test_repo_browser_surface`` נכשלה עליו גם על הקוד שלפני השינוי). בשניהם הכתובת שנחסמה בתוך המחרוזת.
        csp_block = text.startswith("Refused to load") or (
            text.startswith("Loading the ") and "violates the following Content Security Policy" in text)
        if csp_block and "'http://127.0.0.1" not in text:
            return
        self._errors.append(f"console.error: {text}")

    def api(self, method, path, body=None):
        res = self.context.request.fetch(
            self.server.base_url + path, method=method,
            data=None if body is None else json.dumps(body),
            headers={"Content-Type": "application/json"},
        )
        assert res.ok, (method, path, res.status, res.text())
        return res.json()

    def goto(self, path):
        self.page.goto(self.server.base_url + path, wait_until="load")

    def settle(self):
        poll(self.page, SETTLED_JS, "אין אנימציה שרצה")

    def bubbles(self, nid):
        return self.page.evaluate(BUBBLES_JS, nid)

    def wait_bubbles(self, nid, count):
        poll(self.page, "([nid, n]) => { const r = document.querySelector(`.sticky-note[data-note-id=\"${nid}\"]"
                        " > .sticky-threads`); const k = r ? r.children.length : 0; return {ok: k === n, k}; }",
             f"{count} בועות מעל הפתק", [nid, count])
        self.settle()
        return self.bubbles(nid)

    def panel(self, nid):
        return self.page.evaluate(PANEL_JS, nid)

    def wait_panel(self, nid, state, comments=None):
        """החלונית במצב ``state``, לא באמצע שליחה, ועם ``comments`` תגובות (כשנמסר)."""
        poll(self.page, """([nid, state, n]) => {
              const p = document.querySelector(`.sticky-note[data-note-id="${nid}"] > [data-testid="thread-panel"]`);
              if (!p) return {ok: false, panel: 'אין'};
              const k = p.querySelectorAll('.sticky-thread-comment').length;
              return {ok: p.dataset.state === state && !p.classList.contains('is-busy') && (n === null || k === n),
                      state: p.dataset.state, busy: p.classList.contains('is-busy'), comments: k};
            }""", f"חלונית במצב {state}", [nid, state, comments])
        self.settle()
        return self.panel(nid)

    def wait_more_text(self, nid, index, text):
        """הכפתור שמתחת לתגובה ``index`` נושא את ``text`` ("הצגת הכול · N תווים" או "הצגת פחות"), ואז החלונית.

        **הכפתור נבנה בפריים שאחרי הרינדור** (``requestAnimationFrame`` ב-``_buildThreadComments``), כי ההכרעה
        "האם התגובה ארוכה" דורשת פריסה. קריאה של החלונית מיד אחרי לחיצה מגיעה לפעמים לפני הפריים הזה: נמדד
        ב-19.11.2026, ``test_open_thread_panel_matches_the_design_wide_and_narrow`` נכשל ב-3 מתוך 6 ריצות על
        הקוד שלפני השינוי, עם ``None`` במקום "הצגת פחות"."""
        poll(self.page, """([nid, i, text]) => {
              const c = document.querySelectorAll(`.sticky-note[data-note-id="${nid}"] .sticky-thread-comment`)[i];
              const m = c && c.querySelector('.sticky-thread-more-text');
              return {ok: !!m && m.textContent === text, text: m ? m.textContent : null};
            }""", f'הכפתור "{text}" מתחת לתגובה {index}', [nid, index, text])
        return self.panel(nid)

    def hit(self, x, y):
        return self.page.evaluate(HIT_JS, [x, y])

    def note(self, nid):
        return self.page.locator(NOTE_SEL.format(nid))

    def bubble(self, nid, thread_id):
        return self.note(nid).locator(f':scope > .sticky-threads [data-thread-id="{thread_id}"]')

    def panel_button(self, nid, name):
        return self.note(nid).locator(':scope > [data-testid="thread-panel"]').get_by_role(
            "button", name=name, exact=True)

    def panel_input(self, nid):
        # **תיבת הכתיבה — ולא כל ``.sticky-thread-input``:** גם תיבת העריכה של תגובה נושאת את המחלקה הזו
        # (``_buildCommentEditor``), כדי שכללי הערכה על ``textarea`` יחולו עליה מאותו מקום.
        return self.note(nid).locator(':scope > [data-testid="thread-panel"] .sticky-thread-composer .sticky-thread-input')

    def comments(self, nid):
        return self.page.evaluate(COMMENTS_JS, nid)

    def action_hit(self, x, y):
        return self.page.evaluate(ACTION_HIT_JS, [x, y])

    def comment(self, nid, comment_id):
        return self.note(nid).locator(
            f':scope > [data-testid="thread-panel"] .sticky-thread-comment[data-comment-id="{comment_id}"]')

    def comment_action(self, nid, comment_id, action):
        return self.comment(nid, comment_id).locator(f'.sticky-thread-action[data-action="{action}"]')

    def editor_input(self, nid):
        return self.note(nid).locator(':scope > [data-testid="thread-panel"] .sticky-thread-edit-input')

    def wait_comments(self, nid, check, what):
        """התגובות בחלונית, כשהן כבר במצב ש-``check`` מאשר (פונקציית פייתון על הפלט של ``COMMENTS_JS``)."""
        deadline = time.monotonic() + WAIT_S
        while True:
            seen = self.comments(nid)
            if seen is not None and check(seen):
                self.settle()
                return self.comments(nid)
            if time.monotonic() > deadline:
                raise AssertionError(f"החלונית לא הגיעה למצב תוך {WAIT_S} שניות: {what} — נצפה: {seen!r}")
            time.sleep(0.05)

    def js_errors(self):
        return list(self._errors)


@contextlib.contextmanager
def threads_page(server, executable, db, viewport=DESKTOP, **kwargs):
    with _browser(executable, viewport, scrollbars=kwargs.pop("scrollbars", False)) as browser:
        yield ThreadsPage(browser, server, db, viewport, **kwargs)


# --- נתונים: דרך ה-API של הממשק, והשרשורים דרך המודול שכותב אותם -----------------------


@pytest.fixture(autouse=True)
def _fresh_rate_limits(monkeypatch):
    """מגבלות הקצב של ראוטי הפתקים חיות בזיכרון התהליך (``_RATE_LOG``), והשרת משותף לכל
    הקובץ — בלי איפוס, בדיקה מאוחרת הייתה נחסמת בגלל כתיבות של קודמותיה (T3: מצב משותף בלי
    איפוס בין בדיקות). ``_rate_limit_check`` קורא את השם בזמן הקריאה, ולכן החלפת המילון מספיקה."""
    import webapp.sticky_notes_api as sticky_notes_api

    monkeypatch.setattr(sticky_notes_api, "_RATE_LOG", {})


def _board(tp, name="שרשורים"):
    return tp.api("POST", "/api/note-boards", {"name": name})["board"]["id"]


def _board_note(tp, board, *, x, y, w, h=200, content="פתק על לוח"):
    body = {"content": content, "position": {"x": x, "y": y}, "size": {"width": w, "height": h}}
    return tp.api("POST", f"/api/sticky-notes/board/{board}", body)["id"]


def _thread(db, note_id, *comments, resolved_by=None):
    """שרשור כמו שהמודול כותב אותו. ``comments`` — ``(כותב, גוף, לפני כמה דקות)``, לפי הסדר;
    ``resolved_by`` — ``(כותב, לפני כמה דקות)``. המספר "שרשור N" נקבע לפי זמן היצירה, ולכן
    שרשורים נזרעים מהישן לחדש."""
    coll = db[nt.NOTE_THREADS_COLLECTION]
    now = datetime.now(timezone.utc)
    (author, body, ago), *rest = comments
    res = nt.create_thread(coll, user_id=USER_ID, note_id=note_id, author=author, body=body,
                           now=now - timedelta(minutes=ago))
    assert res["ok"], res
    tid = res["thread_id"]
    for author, body, ago in rest:
        res = nt.add_comment(coll, user_id=USER_ID, note_id=note_id, thread_id=tid, author=author,
                             body=body, now=now - timedelta(minutes=ago))
        assert res["ok"], res
    if resolved_by is not None:
        author, ago = resolved_by
        res = nt.resolve_thread(coll, user_id=USER_ID, note_id=note_id, thread_id=tid, author=author,
                                now=now - timedelta(minutes=ago))
        assert res["ok"], res
    return tid


def _doc(db, tid):
    return db[nt.NOTE_THREADS_COLLECTION].find_one({"_id": ObjectId(tid)})


def _wait_doc(db, tid, check, what, tp=None, nid=None):
    """השרשור במסד, כשהוא כבר במצב ש-``check`` מאשר — המסד הוא מה שנבדק, לא התשובה.

    עם ``tp`` ו-``nid``, כשל מביא איתו גם את עקבת הכתיבות של העמוד (``ThreadsPage.writes``) ואת מצב החלונית
    — האם הבקשה יצאה, מה השרת ענה, ומה המשתמש רואה עכשיו."""
    deadline = time.monotonic() + WAIT_S
    while True:
        doc = _doc(db, tid)
        if doc is not None and check(doc):
            return doc
        if time.monotonic() > deadline:
            seen = None if doc is None else {k: doc.get(k) for k in
                                             ("status", "comment_count", "last_author_kind", "resolved_by")}
            trail = ""
            if tp is not None and nid is not None:
                ui = tp.page.evaluate(PANEL_UI_JS, nid)
                trail = f" — כתיבות מהעמוד: {tp.writes[-8:]!r} — החלונית: {ui!r}"
            raise AssertionError(f"המסד לא הגיע למצב תוך {WAIT_S} שניות: {what} — נצפה: {seen!r}{trail}")
        time.sleep(0.1)


def _bodies(doc):
    return [c["body"] for c in doc["comments"]]


def _near(a, b, tol=0.5):
    return abs(a - b) <= tol


def _center_x(rect):
    return (rect["left"] + rect["right"]) / 2


def _assert_clean(tp):
    assert tp.js_errors() == [], f"שגיאות JS בעמוד: {tp.js_errors()}"


# --- בועות ----------------------------------------------------------------------------


def test_bubbles_sit_on_the_note_as_designed(wired_mongo, admin_live_server, chromium_executable):
    """מצבים 2–3 בעיצוב: גוון לפי המספר, ✓ לשרשור שנפתר, "מחכה לך", ומידות — ושטח לחיצה 44×44
    לכל בועה, בלי חפיפה בין שכנות."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=300, y=240, w=260)
        t1 = _thread(db, nid, (USER, "כשיש בפתק קוד באנגלית, השורות מתהפכות.", 30),
                     (CC, "מצאתי את המקור.", 12))
        t2 = _thread(db, nid, (GEMINI, "בדקתי ניגודיות.", 28), (USER, "מעולה, תודה.", 27),
                     resolved_by=(USER, 26))
        t3 = _thread(db, nid, (USER, "עוד שאלה.", 5))
        tp.goto(f"/boards/{board}")
        row = tp.wait_bubbles(nid, 3)
        slots, pad = row["slots"], row["pad"]

        assert [s["id"] for s in slots] == [t1, t2, t3]
        assert [s["kind"] for s in slots] == ["thread"] * 3
        assert [s["text"] for s in slots] == ["2", "✓", "1"]
        assert [s["label"] for s in slots] == [
            "שרשור 1 · 2 תגובות · מחכה לך", "שרשור 2 · 2 תגובות · נפתר", "שרשור 3 · 1 תגובה"]
        for s in slots:
            assert _near(s["rect"]["width"], PILL_W) and _near(s["rect"]["height"], PILL_H), s["rect"]
            assert s["radius"] == PILL_RADIUS
        # גוון לפי המספר; נפתר — כרומה 0.03 ושקיפות .6
        assert [s["bg"] for s in slots] == [TONES[0], RESOLVED_TONES[1], TONES[2]]
        assert [s["opacity"] for s in slots] == ["1", "0.6", "1"]
        # "מחכה לך": 10px, מסגרת 2px בצבע הלוח, 4px מעל ומחוץ לפינה (שמאל, ב-RTL)
        waiting = slots[0]["waiting"]
        assert waiting is not None and slots[1]["waiting"] is None and slots[2]["waiting"] is None
        assert waiting["bg"] == WAITING_RED and waiting["borderWidth"] == "2px"
        assert waiting["borderColor"] == row["surfaceBg"], (waiting, row["surfaceBg"])
        assert _near(waiting["rect"]["width"], 14) and _near(waiting["rect"]["height"], 14)
        assert _near(waiting["rect"]["top"], slots[0]["rect"]["top"] - 4)
        assert _near(waiting["rect"]["left"], slots[0]["rect"]["left"] - 4)

        # 14px מהקצה (מימין, ב-RTL), ו-44 בין מרכזים — מימין ← לשמאל
        assert _near(slots[0]["rect"]["right"], pad["right"] - EDGE), (slots[0]["rect"], pad)
        centers = [_center_x(s["rect"]) for s in slots]
        assert all(_near(a - b, PITCH) for a, b in zip(centers, centers[1:])), centers
        for s in slots:
            # מקל 2×10 מתחת לבועה, ונקודת עיגון 7px שמרכזה על קו הפתק
            assert _near(s["stick"]["width"], STICK_W) and _near(s["stick"]["height"], STICK_H), s["stick"]
            assert _near(s["stick"]["top"], s["rect"]["bottom"]) and _near(_center_x(s["stick"]), _center_x(s["rect"]))
            assert _near(s["anchor"]["width"], ANCHOR) and _near(s["anchor"]["top"], s["stick"]["bottom"])
            assert _near((s["anchor"]["top"] + s["anchor"]["bottom"]) / 2, pad["top"]), (s["anchor"], pad)
        assert slots[1]["stickBorder"] == "dotted 2px"   # מקל מנוקד לשרשור שנפתר

        # שטח הלחיצה: 44×44 לכל בועה — מראש אזור הבועות עד קו הפתק — ונוגע בשכנה בלי לחפוף.
        # **בדיקת הפגיעה של כרומיום מעגלת את הקופסאות לפיקסלים שלמים** (נמדד: הפתק עצמו נתפס
        # מ-0.8px לפני המלבן שלו), ולכן הגבולות החיצוניים נבדקים בפער של 1.5px. הגבול בין שתי
        # שכנות נבדק בחצי פיקסל: שתיהן באותה שכבה, והעיגול זהה לשתיהן.
        for s, cx in zip(slots, centers):
            for dx in (-21.5, 21.5):
                for y in (pad["top"] - ZONE + 0.5, pad["top"] - 0.5):
                    assert tp.hit(cx + dx, y) == s["id"], (s["id"], dx, y)
            assert tp.hit(cx, pad["top"] - ZONE - 1.5) != s["id"]
        mid = pad["top"] - ZONE / 2
        for (a, ca), (b, _cb) in zip(zip(slots, centers), zip(slots[1:], centers[1:])):
            boundary = ca - PITCH / 2
            assert tp.hit(boundary + 0.5, mid) == a["id"] and tp.hit(boundary - 0.5, mid) == b["id"]
        assert tp.hit(centers[0] + PITCH / 2 + 1.5, mid) not in {s["id"] for s in slots}
        assert tp.hit(centers[-1] - PITCH / 2 - 1.5, mid) not in {s["id"] for s in slots}

        # 💬 בשורת הפעולות, אחרי 📌 ולפני ↶ (העיצוב; הכרעה 1-ב). 🔔, שישב לפניו בעיצוב, עבר
        # לתפריט ⋮ שבסוף השורה.
        order = tp.page.evaluate("""(nid) => [...document.querySelector(`.sticky-note[data-note-id="${nid}"]`
            + ' .sticky-note-actions').children].map((b) => b.textContent.trim())""", nid)
        i = order.index("💬")
        assert order[i - 1] == "📌" and order[i + 1] == "↶", order

        # לחיצה בשטח הלחיצה, מעל הבועה הגלויה — פותחת את השרשור שלה
        tp.page.mouse.click(centers[2] + 19, slots[2]["rect"]["top"] - 3)
        panel = tp.wait_panel(nid, "open", 1)
        assert panel["title"] == "שרשור 3"
        _assert_clean(tp)


def test_overflow_bubble_follows_the_design_formula_and_lists_the_rest(
        wired_mongo, admin_live_server, chromium_executable):
    """מצב 7: מספר הבועות הגלויות הוא floor((רוחב − 20) / 44) − 1, ואחריהן "+N" עם הרשימה —
    ונקודת "מחכה לך" על "+N" כשאחד המוסתרים מחכה. ובגבולות: כשהכול נכנס — אין "+N"."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        narrow = _board_note(tp, board, x=500, y=240, w=260, h=230)
        ids = [
            _thread(db, narrow, (USER, "א", 70), (CC, "ב", 69), (USER, "ג", 68)),   # 1: 3
            _thread(db, narrow, (USER, "א", 60), resolved_by=(USER, 59)),        # 2: ✓
            _thread(db, narrow, (USER, "א", 50), (USER, "ב", 49)),               # 3: 2
            _thread(db, narrow, (USER, "א", 40)),                                # 4: 1
            _thread(db, narrow, (USER, "א", 30)),                                # 5 — מוסתר
            _thread(db, narrow, (USER, "א", 20), (GEMINI, "ב", 19)),             # 6 — מוסתר, מחכה
            _thread(db, narrow, (USER, "א", 10), resolved_by=(CC, 9)),           # 7 — מוסתר, נפתר
        ]
        # שני פתקים על גבול הנוסחה, עם ארבעה שרשורים: 196 = 20 + 4·44 — נכנסים בדיוק; 195 — לא.
        exact = _board_note(tp, board, x=80, y=560, w=196)
        short = _board_note(tp, board, x=420, y=560, w=195)
        for nid in (exact, short):
            for k in range(4):
                _thread(db, nid, (USER, f"שרשור {k}", 40 - k))
        tp.goto(f"/boards/{board}")

        row = tp.wait_bubbles(narrow, 5)
        visible = (260 - 20) // PITCH - 1
        assert visible == 4
        slots = row["slots"]
        assert [s["kind"] for s in slots] == ["thread"] * visible + ["chip"]
        assert [s["text"] for s in slots] == ["3", "✓", "2", "1", "+3"]
        assert [s["id"] for s in slots[:visible]] == ids[:visible]
        chip = slots[-1]
        assert chip["bg"] == CHIP_BG and _near(chip["rect"]["width"], PILL_W)
        assert chip["waiting"] is not None and chip["waiting"]["bg"] == WAITING_RED
        centers = [_center_x(s["rect"]) for s in slots]
        assert all(_near(a - b, PITCH) for a, b in zip(centers, centers[1:])), centers
        assert tp.wait_bubbles(exact, 4)["slots"][-1]["kind"] == "thread"          # כולם נכנסים
        assert [s["kind"] for s in tp.bubbles(short)["slots"]] == ["thread", "thread", "chip"]
        assert tp.bubbles(short)["slots"][-1]["text"] == "+2"

        # הרשימה: יושרה לקצה של "+N" (ימין, ב-RTL), 10px מתחת לראש הפתק, והחץ מעל מרכזו
        tp.bubble(narrow, "more").click()
        menu = poll(tp.page, """(nid) => {
            const m = document.querySelector(`.sticky-note[data-note-id="${nid}"] > .sticky-thread-menu`);
            if (!m) return {ok: false};
            const r = m.getBoundingClientRect();
            const a = m.querySelector('.sticky-thread-arrow').getBoundingClientRect();
            return {ok: true, left: r.left, right: r.right, top: r.top, width: r.width, arrow: (a.left + a.right) / 2,
                    items: [...m.querySelectorAll('[role="menuitem"]')].map((i) => [
                      i.dataset.threadId, i.querySelector('.sticky-thread-menu-name').textContent,
                      i.querySelector('.sticky-thread-menu-meta').textContent,
                      !!i.querySelector('.sticky-thread-menu-waiting')]),
                    focused: document.activeElement && document.activeElement.dataset.threadId};
        }""", "רשימת +N נפתחה", narrow)
        assert menu["items"] == [[ids[4], "שרשור 5", "1 תגובה", False],
                                 [ids[5], "שרשור 6", "2 תגובות", True],
                                 [ids[6], "שרשור 7", "✓ נפתר", False]]
        chip = tp.bubbles(narrow)["slots"][-1]
        assert chip["expanded"] == "true" and PAPER + " 0px 0px 0px 2px" in chip["shadow"]
        assert _near(menu["right"], chip["rect"]["right"], 1) and _near(menu["width"], 200)
        assert _near(menu["top"], row["pad"]["top"] + PANEL_TOP, 1)
        assert _near(menu["arrow"], _center_x(chip["rect"]), 1)
        assert menu["focused"] == ids[4]                       # הפוקוס על הפריט הראשון

        # Escape סוגר ומחזיר את הפוקוס ל-"+N"; לחיצה מחוץ לרשימה סוגרת גם היא
        tp.page.keyboard.press("Escape")
        poll(tp.page, "() => !document.querySelector('.sticky-thread-menu')", "הרשימה נסגרה")
        assert tp.page.evaluate("() => document.activeElement.dataset.threadId") == "more"
        tp.bubble(narrow, "more").click()
        tp.page.wait_for_selector(".sticky-thread-menu")
        spot = poll(tp.page, EMPTY_POINT_JS, "נקודה ריקה בלוח")
        tp.page.mouse.click(spot["x"], spot["y"])
        poll(tp.page, "() => !document.querySelector('.sticky-thread-menu')", "לחיצה בחוץ סגרה את הרשימה")

        # בחירה מהרשימה פותחת את השרשור; "+N" פעיל, והחלונית מצביעה עליו
        tp.bubble(narrow, "more").click()
        tp.page.locator(f'.sticky-thread-menu [data-thread-id="{ids[5]}"]').click()
        panel = tp.wait_panel(narrow, "open", 2)
        assert panel["title"] == "שרשור 6"
        chip = tp.bubbles(narrow)["slots"][-1]
        assert chip["active"] and _near(_center_x(panel["arrow"]), _center_x(chip["rect"]), 1)

        # הפתק הורחב (כמו בשינוי גודל ביד) — הכול נכנס, ו-"+N" נעלם
        tp.page.evaluate("(nid) => { document.querySelector(`.sticky-note[data-note-id=\"${nid}\"]`)"
                         ".style.width = '360px'; }", narrow)
        assert [s["kind"] for s in tp.wait_bubbles(narrow, 7)["slots"]] == ["thread"] * 7
        _assert_clean(tp)


# --- החלונית --------------------------------------------------------------------------


def test_open_thread_panel_matches_the_design_wide_and_narrow(
        wired_mongo, admin_live_server, chromium_executable):
    """מצבים 4, 6a ו-6b: החלונית בפתק רחב (360) ובפתק צר מ-376 (280), כל כותב בצבע שלו, זמן יחסי
    (מקוצר בחלונית הצרה), ותגובה ארוכה שנחתכת ב-6 שורות עם "הצגת הכול"."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        wide = _board_note(tp, board, x=60, y=260, w=420, h=260)
        narrow = _board_note(tp, board, x=760, y=260, w=NARROW_BELOW - 1, h=260)
        t1 = _thread(db, wide, (USER, "כשיש בפתק קוד באנגלית, השורות מתהפכות. אפשר לבדוק למה?", 20),
                     (CC, LONG_TEXT, 12), (CLAUDE, "עברתי על השינוי. ממליץ להוסיף.", 4),
                     (GEMINI, "בדקתי.", 4), (CURSOR, "גם אני.", 4), (NAMELESS, "ואני.", 4))
        t2 = _thread(db, narrow, (USER, "שאלה קצרה", 20), (CC, "תשובה קצרה", 12))
        tp.goto(f"/boards/{board}")
        row = tp.wait_bubbles(wide, 1)
        tp.bubble(wide, t1).click()
        tp.wait_panel(wide, "open", 6)
        # הכפתור של התגובה הארוכה נבנה בפריים שאחרי הרינדור — ורק אחריו "אין כפתור" בשאר התגובות הוא טענה.
        panel = tp.wait_more_text(wide, 1, f"הצגת הכול · {len(LONG_TEXT)} תווים")
        pad = row["pad"]
        bubble = tp.bubbles(wide)["slots"][0]

        assert not panel["narrow"] and _near(panel["rect"]["width"], PANEL_W)
        assert _near(panel["rect"]["top"], pad["top"] + PANEL_TOP)
        assert _near(panel["rect"]["right"], pad["right"] - PANEL_SIDE)
        assert (panel["bg"], panel["color"], panel["radius"]) == (PAPER, INK, "12px")
        assert _near(_center_x(panel["arrow"]), _center_x(bubble["rect"]), 1)          # החץ מעל הבועה
        # החץ: ריבוע 12px מסובב, ``top: -6px`` — מרכזו על הקצה העליון של החלונית (המלבן של
        # ריבוע מסובב גדול ממנו, ולכן נמדד המרכז)
        assert _near((panel["arrow"]["top"] + panel["arrow"]["bottom"]) / 2, panel["rect"]["top"], 1)
        assert bubble["active"] and PAPER + " 0px 0px 0px 2px" in bubble["shadow"]     # טבעת 2px בצבע החלונית
        assert (panel["title"], panel["meta"], panel["dot"]["bg"]) == ("שרשור 1", "· 6 תגובות", TONES[0])
        assert panel["bodyMaxHeight"] == "420px"

        comments = panel["comments"]
        assert [c["tone"] for c in comments] == ["user", "cc", "claude", "gemini", "agent", "agent"]
        assert [c["bg"] for c in comments] == [AUTHOR_BG[c["tone"]] for c in comments]
        assert [c["avatarBg"] for c in comments] == [AVATAR_BG[c["tone"]] for c in comments]
        assert [c["author"] for c in comments] == [ME, "CC", "Claude", "Gemini", "Cursor", nt.UNKNOWN_AGENT_LABEL]
        assert [c["avatar"] for c in comments] == [ME_INITIALS, "CC", "C", "G", "C", nt.UNKNOWN_AGENT_LABEL[0]]
        assert [c["workingOn"] for c in comments] == [
            "", "· תיקון כיוון קוד", "· סקירת קוד", "· בדיקת נגישות", "· בדיקה", "· בדיקה"]
        assert [c["time"] for c in comments[:3]] == ["לפני 20 דק׳", "לפני 12 דק׳", "לפני 4 דק׳"]

        # התגובה הארוכה: 6 שורות, ו"הצגת הכול · N תווים" — N בנקודות קוד, כמו בעיצוב
        long = comments[1]
        assert long["clamped"] and _near(long["bodyHeight"], 6 * long["lineHeight"], 1), long
        assert long["more"] == f"הצגת הכול · {len(LONG_TEXT)} תווים"
        assert [c["more"] for c in comments if c is not long] == [None] * 5
        tp.note(wide).get_by_role("button", name=long["more"]).click()
        opened = tp.wait_more_text(wide, 1, "הצגת פחות")["comments"][1]
        assert not opened["clamped"] and opened["bodyHeight"] > 6 * opened["lineHeight"]
        assert opened["more"] == "הצגת פחות"
        tp.note(wide).get_by_role("button", name="הצגת פחות").click()
        assert tp.panel(wide)["comments"][1]["clamped"]

        # תיבת הכתיבה (מצב 4)
        assert panel["input"]["placeholder"] == "כתיבת תשובה…" and panel["input"]["bg"] == "rgb(255, 255, 255)"
        assert panel["input"]["color"] == INK
        assert panel["counter"]["text"] == f"0 / {COMMENT_CAP:,}"
        assert panel["buttons"] == [["✓ נפתר", False], ["שליחה", True]]

        # פתק צר מ-376: חלונית של 280, זמן מקוצר. ופתיחתה סוגרת את החלונית בפתק השני.
        tp.bubble(narrow, t2).click()
        small = tp.wait_panel(narrow, "open", 2)
        assert tp.panel(wide) == {"open": False}
        npad = tp.bubbles(narrow)["pad"]
        assert small["narrow"] and _near(small["rect"]["width"], PANEL_NARROW_W)
        assert _near(small["rect"]["right"], npad["right"] - PANEL_SIDE)
        assert [c["time"] for c in small["comments"]] == ["20 דק׳", "12 דק׳"]
        assert small["bodyMaxHeight"] == "400px"
        _assert_clean(tp)


def test_new_thread_is_saved_only_with_its_first_comment(wired_mongo, admin_live_server, chromium_executable):
    """מצב 8: 💬 פותח שרשור חדש — בועה מקווקוות עם "+" בגוון הבא — ושום דבר אינו נכתב עד
    התגובה הראשונה. סגירה בלי שליחה מבטלת אותו, והטיוטה נשמרת. ואחרי השליחה — נקרא מהמסד."""
    db = wired_mongo.get_db()
    coll = db[nt.NOTE_THREADS_COLLECTION]
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=200, y=260, w=420, h=260)
        _thread(db, nid, (USER, "א", 30), (CC, "ב", 29))
        _thread(db, nid, (USER, "א", 20), (USER, "ב", 19), (USER, "ג", 18))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 2)
        threads_btn = tp.note(nid).locator(".sticky-note-threads-btn")
        threads_btn.click()
        row = tp.wait_bubbles(nid, 3)
        new = row["slots"][-1]
        panel = tp.wait_panel(nid, "new", 0)

        assert threads_btn.get_attribute("aria-pressed") == "true"
        assert tp.page.evaluate("(b) => [getComputedStyle(b).backgroundColor, getComputedStyle(b).borderRadius]",
                                threads_btn.element_handle()) == [PRESSED_BG, "7px"]
        assert (new["kind"], new["text"], new["active"]) == ("new", "+", True)
        assert new["border"] == f"dashed 2px {TONES[2]}" and new["color"] == TONES[2]   # הגוון הבא בתור
        assert new["bg"] == row["surfaceBg"] and PAPER + " 0px 0px 0px 2px" in new["shadow"]
        assert new["stickBorder"] == "dashed 2px"
        assert (panel["title"], panel["meta"]) == ("שרשור 3", "· חדש")
        assert panel["dot"]["border"] == "dashed 2px oklch(0.62 0.1 300)"
        assert panel["hint"] == "השרשור נשמר עם שליחת התגובה הראשונה. סגירה בלי שליחה מבטלת אותו."
        assert panel["input"]["placeholder"] == "על מה השרשור?" and panel["input"]["focused"]
        assert panel["buttons"] == [["ביטול", False], ["שליחה", True]]
        assert _near(_center_x(panel["arrow"]), _center_x(new["rect"]), 1)
        assert coll.count_documents({"note_id": nid}) == 2                     # שום דבר לא נכתב

        # ביטול: הבועה החדשה נעלמת, שום דבר לא נכתב — והטיוטה חוזרת בפתיחה הבאה
        tp.panel_input(nid).fill("טיוטה")
        tp.panel_button(nid, "ביטול").click()
        tp.wait_bubbles(nid, 2)
        assert tp.panel(nid) == {"open": False} and threads_btn.get_attribute("aria-pressed") == "false"
        threads_btn.click()
        assert tp.wait_panel(nid, "new", 0)["input"]["value"] == "טיוטה"
        assert coll.count_documents({"note_id": nid}) == 2

        text = "האם צריך גם בדיקה בדפדפן?"
        tp.panel_input(nid).fill(text)
        tp.panel_button(nid, "שליחה").click()
        panel = tp.wait_panel(nid, "open", 1)
        assert (panel["title"], panel["meta"]) == ("שרשור 3", "· 1 תגובה")
        assert panel["comments"][0]["body"] == text and panel["comments"][0]["author"] == ME
        assert panel["input"]["value"] == ""
        created = coll.find_one({"note_id": nid, "comment_count": 1})
        assert created is not None, list(coll.find({"note_id": nid}, {"comments": 0}))
        assert (created["status"], created["last_author_kind"], _bodies(created)) == ("open", "user", [text])
        assert created["comments"][0]["author"]["kind"] == "user"
        row = tp.bubbles(nid)
        assert [s["kind"] for s in row["slots"]] == ["thread"] * 3
        assert row["slots"][-1]["id"] == str(created["_id"]) and row["slots"][-1]["bg"] == TONES[2]
        assert threads_btn.get_attribute("aria-pressed") == "false"

        # נקרא שוב מהמסד: אחרי טעינה מחדש — שלוש בועות, והשרשור החדש עם התגובה שלו
        tp.goto(f"/boards/{board}")
        assert [s["text"] for s in tp.wait_bubbles(nid, 3)["slots"]] == ["2", "3", "1"]
        _assert_clean(tp)


def test_reply_resolve_and_reopen_are_saved_and_read_back(wired_mongo, admin_live_server, chromium_executable):
    """הסבב המלא, דרך הכפתורים: תשובה, "✓ נפתר" עם משפט סיכום, תשובה בלי פתיחה, תשובה שפותחת
    (Ctrl+Enter), סגירה בלי טקסט, ו"פתיחה מחדש" — וכל צעד נקרא מהמסד, וגם אחרי טעינה מחדש."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=200, y=260, w=420, h=260)
        tid = _thread(db, nid, (USER, "שאלה", 40), (CC, "תשובה", 30))
        tp.goto(f"/boards/{board}")
        assert tp.wait_bubbles(nid, 1)["slots"][0]["waiting"] is not None
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)

        # 1. תשובה ("שליחה")
        tp.panel_input(nid).fill("תשובה ראשונה")
        tp.panel_button(nid, "שליחה").click()
        panel = tp.wait_panel(nid, "open", 3)
        doc = _wait_doc(db, tid, lambda d: d["comment_count"] == 3, "התשובה נשמרה")
        assert (doc["status"], doc["last_author_kind"], _bodies(doc)[-1]) == ("open", "user", "תשובה ראשונה")
        assert panel["input"]["value"] == "" and panel["counter"]["text"] == f"0 / {COMMENT_CAP:,}"
        bubble = tp.bubbles(nid)["slots"][0]
        assert bubble["text"] == "3" and bubble["waiting"] is None              # כבר לא מחכה לי

        # 2. "✓ נפתר" עם טקסט: נשלח כמשפט סיכום, והשרשור נסגר באותה כתיבה (הכרעה 2-א)
        tp.panel_input(nid).fill("סיכום: תוקן")
        tp.panel_button(nid, "✓ נפתר").click()
        panel = tp.wait_panel(nid, "resolved", 0)
        doc = _wait_doc(db, tid, lambda d: d["status"] == "resolved", "השרשור נסגר")
        assert doc["comment_count"] == 4 and _bodies(doc)[-1] == "סיכום: תוקן"
        assert doc["resolved_by"]["kind"] == "user"
        assert (panel["title"], panel["titleColor"], panel["meta"]) == ("שרשור 1", MUTED, "")
        assert panel["resolvedLabel"] == f"נפתר ע״י {ME}, עכשיו" and panel["resolvedCount"] == "4 תגובות"
        assert panel["buttons"] == [["שליחה בלי פתיחה", True], ["שליחה ופתיחה מחדש", True]]
        bubble = tp.bubbles(nid)["slots"][0]
        assert (bubble["text"], bubble["resolved"], bubble["bg"]) == ("✓", True, RESOLVED_TONES[0])

        # 3. תשובה בלי פתיחה — המונה בעיצוב (מצב 9): "41 / 4,000"
        text = "לתיעוד: אותו תיקון נכנס גם לגרסת המובייל."
        tp.panel_input(nid).fill(text)
        panel = tp.panel(nid)
        assert panel["counter"]["text"] == f"41 / {COMMENT_CAP:,}"
        assert panel["buttons"] == [["שליחה בלי פתיחה", False], ["שליחה ופתיחה מחדש", False]]
        tp.panel_button(nid, "שליחה בלי פתיחה").click()
        poll(tp.page, """(nid) => { const c = document.querySelector(`.sticky-note[data-note-id="${nid}"]
              .sticky-thread-resolved-count`);
              return {ok: !!c && c.textContent === '5 תגובות', seen: c && c.textContent}; }""",
             "המונה בשורת 'נפתר' עלה ל-5", nid)
        doc = _wait_doc(db, tid, lambda d: d["comment_count"] == 5, "התשובה בלי פתיחה נשמרה")
        assert doc["status"] == "resolved" and doc["resolved_by"]["kind"] == "user"
        assert _bodies(doc)[-1] == text and doc["last_author_kind"] == "user"
        assert tp.panel(nid)["state"] == "resolved" and tp.bubbles(nid)["slots"][0]["text"] == "✓"

        # 4. תשובה שפותחת — הפעולה הראשית של המצב, ב-Ctrl+Enter
        tp.panel_input(nid).fill("עוד שאלה")
        tp.panel_input(nid).press("Control+Enter")
        tp.wait_panel(nid, "open", 6)
        doc = _wait_doc(db, tid, lambda d: d["comment_count"] == 6, "התשובה שפותחת נשמרה")
        assert (doc["status"], doc["resolved_by"], doc["resolved_at"]) == ("open", None, None)
        assert tp.bubbles(nid)["slots"][0]["text"] == "6"

        # 5. "✓ נפתר" בלי טקסט: אין תגובה חדשה, ומי שכתב אחרון לא זז
        tp.panel_button(nid, "✓ נפתר").click()
        tp.wait_panel(nid, "resolved", 0)
        doc = _wait_doc(db, tid, lambda d: d["status"] == "resolved", "נסגר בלי סיכום")
        assert doc["comment_count"] == 6 and doc["last_author_kind"] == "user"

        # 6. "פתיחה מחדש" — בשורה המקופלת
        tp.note(nid).locator(".sticky-thread-resolved-row").click()
        panel = tp.wait_panel(nid, "resolved", 6)
        assert panel["resolvedExpanded"] == "true" and panel["reopen"] == {"disabled": False}
        tp.panel_button(nid, "פתיחה מחדש").click()
        tp.wait_panel(nid, "open", 6)
        doc = _wait_doc(db, tid, lambda d: d["status"] == "open", "נפתח מחדש")
        assert doc["resolved_by"] is None and doc["comment_count"] == 6

        # נקרא שוב מהמסד, דרך העמוד: הבועה והתגובות — כפי שנשמרו, בסדר שנשמרו
        tp.goto(f"/boards/{board}")
        assert tp.wait_bubbles(nid, 1)["slots"][0]["text"] == "6"
        tp.bubble(nid, tid).click()
        panel = tp.wait_panel(nid, "open", 6)
        assert [c["body"] for c in panel["comments"]] == _bodies(_doc(db, tid))
        assert [c["author"] for c in panel["comments"]] == [ME, "CC", ME, ME, ME, ME]
        _assert_clean(tp)


def test_failures_keep_the_text_and_say_what_happened(wired_mongo, admin_live_server, chromium_executable):
    """כשל רשת, שרשור שנסגר בינתיים (409 אמיתי מהשרת), וסוכן שענה בינתיים — הטקסט נשאר, ההודעה
    בעברית, הכפתורים משתחררים, והמוצג תואם למסד. והמונה סופר נקודות קוד, כמו השרת."""
    db = wired_mongo.get_db()
    coll = db[nt.NOTE_THREADS_COLLECTION]
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=200, y=260, w=420, h=260)
        tid = _thread(db, nid, (USER, "שאלה", 40), (CC, "תשובה", 30))
        other = _thread(db, nid, (USER, "שרשור שני", 20))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 2)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)

        # כשל רשת: ההודעה, הטקסט נשאר, הכפתורים משתחררים — ושום דבר לא נכתב
        pattern = f"**/api/sticky-notes/note/{nid}/threads/{tid}/comments"
        tp.page.route(pattern, lambda route: route.abort())
        tp.panel_input(nid).fill("טקסט שלא יאבד")
        tp.panel_button(nid, "שליחה").click()
        poll(tp.page, """(nid) => { const e = document.querySelector(`.sticky-note[data-note-id="${nid}"]
              [data-testid="thread-error"]`); return !!e && !e.hidden && !!e.textContent; }""", "הודעת שגיאה", nid)
        panel = tp.panel(nid)
        assert panel["error"] == "השליחה לא הגיעה לשרת — הטקסט נשאר בתיבה, נסו שוב."
        assert panel["input"]["value"] == "טקסט שלא יאבד" and not panel["busy"] and not panel["input"]["readOnly"]
        assert panel["buttons"] == [["✓ נפתר", False], ["שליחה", False]]
        assert _doc(db, tid)["comment_count"] == 2
        tp.page.unroute(pattern)
        tp.panel_button(nid, "שליחה").click()                     # ניסיון חוזר — עובר
        panel = tp.wait_panel(nid, "open", 3)
        assert panel["error"] == "" and _bodies(_doc(db, tid))[-1] == "טקסט שלא יאבד"

        # השרשור נסגר בינתיים (סוכן סגר דרך ה-MCP): השרת עונה 409, ההודעה נשארת, והחלונית
        # נטענת מחדש למצב שבמסד — נפתר.
        res = nt.resolve_thread(coll, user_id=USER_ID, note_id=nid, thread_id=tid, author=CC)
        assert res["ok"], res
        tp.panel_input(nid).fill("סיכום שאיחר")
        tp.panel_button(nid, "✓ נפתר").click()
        panel = tp.wait_panel(nid, "resolved", 0)
        assert panel["error"] == "השרשור כבר נסגר בינתיים."
        assert panel["resolvedLabel"].startswith("נפתר ע״י CC")
        assert panel["input"]["value"] == "סיכום שאיחר"
        assert _doc(db, tid)["comment_count"] == 3                # הסיכום לא נכתב

        # סוכן ענה בינתיים: אחרי השליחה מוצגות גם התגובה שלו וגם שלי — מהמסד
        tp.bubble(nid, other).click()
        tp.wait_panel(nid, "open", 1)
        res = nt.add_comment(coll, user_id=USER_ID, note_id=nid, thread_id=other, author=CLAUDE, body="ענה בינתיים")
        assert res["ok"], res
        tp.panel_input(nid).fill("התשובה שלי")
        tp.panel_button(nid, "שליחה").click()
        panel = tp.wait_panel(nid, "open", 3)
        assert [c["body"] for c in panel["comments"]] == ["שרשור שני", "ענה בינתיים", "התשובה שלי"]
        assert [c["body"] for c in panel["comments"]] == _bodies(_doc(db, other))

        # המונה סופר נקודות קוד (``[...s].length``), כמו השרת: אימוג'י אחד הוא תו אחד
        tp.panel_input(nid).fill("😀" * 3)
        assert tp.panel(nid)["counter"]["text"] == f"3 / {COMMENT_CAP:,}"
        tp.panel_input(nid).fill("😀" * (COMMENT_CAP + 1))
        panel = tp.panel(nid)
        assert panel["counter"]["text"] == f"{COMMENT_CAP + 1:,} / {COMMENT_CAP:,}" and panel["counter"]["over"]
        assert panel["counter"]["color"] == "rgb(185, 28, 28)"
        assert panel["buttons"] == [["✓ נפתר", True], ["שליחה", True]]
        # בדיוק בתקרה — עובר, והשרת מסכים: 4,000 אימוג'י הם 4,000 תווים גם שם
        tp.panel_input(nid).fill("😀" * COMMENT_CAP)
        assert tp.panel(nid)["buttons"] == [["✓ נפתר", False], ["שליחה", False]]
        tp.panel_button(nid, "שליחה").click()
        tp.wait_panel(nid, "open", 4)
        assert _bodies(_doc(db, other))[-1] == "😀" * COMMENT_CAP
        _assert_clean(tp)


def test_a_stuck_request_releases_the_panel_at_its_own_deadline(
        wired_mongo, admin_live_server, chromium_executable):
    """בקשה שאינה חוזרת לעולם אינה משאירה את החלונית נעולה: יש לה תקרה משלה
    (``API_FETCH_TIMEOUT_MS``, 15 שניות), ואחריה ההודעה, הטקסט נשאר, והכפתורים משתחררים
    (``bugbot-rules/wait-without-own-deadline.md``)."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=200, y=260, w=420, h=260)
        tid = _thread(db, nid, (USER, "שאלה", 40))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 1)
        held = []
        # הראוט לא עונה לעולם — לא ``fulfill``, לא ``continue_`` ולא ``abort``
        tp.page.route(f"**/api/sticky-notes/note/{nid}/threads/{tid}/comments", lambda route: held.append(route))
        tp.panel_input(nid).fill("נתקע")
        started = time.monotonic()
        tp.panel_button(nid, "שליחה").click()
        poll(tp.page, """(nid) => {
              const p = document.querySelector(`.sticky-note[data-note-id="${nid}"] > [data-testid="thread-panel"]`);
              return !!p && p.classList.contains('is-busy'); }""", "החלונית בשליחה", nid)
        assert tp.panel(nid)["input"]["readOnly"]
        deadline = time.monotonic() + 25
        while tp.panel(nid)["busy"]:
            assert time.monotonic() < deadline, "החלונית נשארה נעולה אחרי התקרה"
            time.sleep(0.25)
        waited = time.monotonic() - started
        assert held, "הבקשה לא הגיעה לראוט שעצר אותה"
        assert 14 <= waited <= 20, waited
        panel = tp.panel(nid)
        assert panel["error"] == "השליחה לא הגיעה לשרת — הטקסט נשאר בתיבה, נסו שוב."
        assert panel["input"]["value"] == "נתקע" and not panel["input"]["readOnly"]
        assert panel["buttons"] == [["✓ נפתר", False], ["שליחה", False]]
        assert _doc(db, tid)["comment_count"] == 1
        _assert_clean(tp)


def test_top_edge_moves_the_bubbles_below_and_opens_the_panel_upwards(
        wired_mongo, admin_live_server, chromium_executable):
    """מצב 10: פתק בפחות מ-44px מהקצה העליון — הבועות בתחתית, הפוכות, והחלונית נפתחת כלפי מעלה
    (bottom 10px, ולכל היותר גובה הפתק פחות 20), עם תיבת כתיבה מצומצמת. וההכרעה מתעדכנת גם
    כשהלוח נגלל."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        # y=1 ולא 0: ``_as_note_response`` מחזיר ``position_y or 100``, כלומר פתק שנשמר ב-0 חוזר
        # ב-100 (באג קיים, מדווח בנפרד). 1px מהקצה — עדיין "פחות מ-44px מהקצה העליון".
        top = _board_note(tp, board, x=200, y=1, w=420, h=260)
        lower = _board_note(tp, board, x=760, y=320, w=300, h=200)
        _board_note(tp, board, x=80, y=1800, w=200, h=200)       # מאריך את הלוח, כדי שאפשר לגלול
        t1 = _thread(db, top, (USER, "איפה נשמרת ההעדפה של רשת הנקודות?", 60),
                     (CLAUDE, "ב-board.settings.grid, לכל לוח בנפרד.", 40))
        _thread(db, top, (USER, "א", 30), (CC, "ב", 20))
        _thread(db, lower, (USER, "א", 30))
        tp.goto(f"/boards/{board}")
        row = tp.wait_bubbles(top, 2)
        pad = row["pad"]
        assert "is-threads-below" in row["cls"], row["cls"]
        for s in row["slots"]:
            # הפוך: נקודה על קו הפתק התחתון, מקל, ואז הבועה
            assert _near((s["anchor"]["top"] + s["anchor"]["bottom"]) / 2, pad["bottom"])
            assert _near(s["stick"]["top"], s["anchor"]["bottom"]) and _near(s["rect"]["top"], s["stick"]["bottom"])
            cx = _center_x(s["rect"])
            for y in (pad["bottom"] + 0.5, pad["bottom"] + ZONE - 0.5):
                assert tp.hit(cx, y) == s["id"], (s["id"], y)
        assert "is-threads-below" not in tp.bubbles(lower)["cls"]

        tp.bubble(top, t1).click()
        panel = tp.wait_panel(top, "open", 2)
        bubble = tp.bubbles(top)["slots"][0]
        assert _near(panel["rect"]["bottom"], pad["bottom"] - PANEL_TOP)
        assert _near(panel["rect"]["right"], pad["right"] - PANEL_SIDE)
        assert panel["rect"]["height"] <= (pad["bottom"] - pad["top"]) - 20 + 0.5
        assert _near((panel["arrow"]["top"] + panel["arrow"]["bottom"]) / 2, panel["rect"]["bottom"], 1)
        assert _near(_center_x(panel["arrow"]), _center_x(bubble["rect"]), 1)
        assert [c["time"] for c in panel["comments"]] == ["לפני שעה", "לפני 40 דק׳"]
        # תיבה מצומצמת: שדה של 36px ו"✓ נפתר" לצידו, באותה שורה — בלי מונה ובלי "שליחה"
        assert _near(panel["input"]["height"], 36) and not panel["counter"]["shown"]
        assert panel["buttons"] == [["✓ נפתר", False]]
        field, actions = panel["inputRect"], panel["actionsRect"]
        assert actions["top"] >= field["top"] - 1 and actions["bottom"] <= field["bottom"] + 1, (field, actions)
        # בפוקוס — התיבה המלאה: השדה, ומתחתיו המונה והכפתורים
        tp.panel_input(top).click()
        panel = tp.panel(top)
        assert panel["input"]["height"] >= 64 and panel["counter"]["shown"]
        assert panel["buttons"] == [["✓ נפתר", False], ["שליחה", True]]
        assert panel["actionsRect"]["top"] >= panel["inputRect"]["bottom"], (panel["inputRect"], panel["actionsRect"])

        # גלילה בגלגלת מביאה את הפתק השני 20px מראש המסך — והבועות שלו עוברות למטה. (בעמוד
        # הלוח ה-``body`` הוא שנגלל; המשטח גדל לגובה הפתקים. הגלגלת מגיעה למי שנגלל בפועל.)
        spot = poll(tp.page, EMPTY_POINT_JS, "נקודה ריקה בלוח")
        tp.page.mouse.move(spot["x"], spot["y"])
        tp.page.mouse.wheel(0, tp.bubbles(lower)["note"]["top"] - 20)
        poll(tp.page, "(nid) => document.querySelector(`.sticky-note[data-note-id=\"${nid}\"]`)"
                      "?.classList.contains('is-threads-below')", "הבועות של הפתק שנגלל עברו למטה", lower)
        _assert_clean(tp)


def test_search_and_minimize_take_the_bubbles_away(wired_mongo, admin_live_server, chromium_executable):
    """החיפוש בפתק יושב באותו מקום מעל הפתק — בזמנו הבועות מוסתרות והחלונית נסגרת. פתק ממוזער:
    אין בועות, 💬 מושבת עם הסבר. ובחזרה — הכול חוזר."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=200, y=260, w=420, h=260, content="- [ ] משימה\n- [ ] עוד משימה")
        tid = _thread(db, nid, (USER, "שאלה", 40))
        _thread(db, nid, (USER, "שאלה", 30))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 2)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 1)

        # **החלונית מכסה את כותרת הפתק** — היא נפתחת 10px מתחת לראשו (העיצוב) — ולכן עכבר אינו
        # מגיע לכפתורים שבה. המקלדת כן: זה המסלול שבו החיפוש נפתח מעל חלונית פתוחה.
        tp.note(nid).locator(".sticky-note-search-btn").focus()
        tp.page.keyboard.press("Enter")
        poll(tp.page, "(nid) => document.querySelector(`.sticky-note[data-note-id=\"${nid}\"]`)"
                      "?.classList.contains('is-searching')", "החיפוש נפתח", nid)
        row = tp.bubbles(nid)
        assert tp.panel(nid) == {"open": False} and not row["rowShown"]
        tp.page.keyboard.press("Escape")
        poll(tp.page, "(nid) => !document.querySelector(`.sticky-note[data-note-id=\"${nid}\"]`)"
                      "?.classList.contains('is-searching')", "החיפוש נסגר", nid)
        row = tp.bubbles(nid)
        assert row["rowShown"] and "is-unclipped" in row["cls"]      # הבועות עדיין מחוץ לפתק

        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 1)
        threads_btn = tp.note(nid).locator(".sticky-note-threads-btn")
        tp.note(nid).get_by_title("מזער").focus()                 # מכוסה בחלונית — כמו החיפוש
        tp.page.keyboard.press("Enter")
        poll(tp.page, "(nid) => document.querySelector(`.sticky-note[data-note-id=\"${nid}\"]`)"
                      "?.classList.contains('is-minimized')", "הפתק מוזער", nid)
        assert tp.panel(nid) == {"open": False} and not tp.bubbles(nid)["slots"]
        assert threads_btn.is_disabled()
        assert threads_btn.get_attribute("title") == "הפתק ממוזער — פתחו אותו כדי לנהל שרשורים"
        tp.note(nid).get_by_title("מזער").click()
        assert len(tp.wait_bubbles(nid, 2)["slots"]) == 2 and not threads_btn.is_disabled()
        _assert_clean(tp)


def test_nothing_the_note_clipped_leaks_out_once_it_has_bubbles(
        wired_mongo, admin_live_server, chromium_executable):
    """פתק עם בועות אינו חותך (``.is-unclipped``) — ומה שהחיתוך הסתיר נחתך עכשיו על ידי הילדים.

    פתק צר, כך ששורת הכפתורים (עם 💬) גולשת מהכותרת, ותוכן ארוך עם פס גלילה גלוי. משווים לפני
    ואחרי שיש בועות: כל מה שמחוץ לפתק בצדדים ומתחת, והפינות מחוץ לקשת — למעלה ולמטה. מעל הפתק
    יושבות הבועות, ולכן הפס שמעליו אינו בהשוואה.
    """
    from PIL import Image, ImageChops  # מוצמד ב-requirements/base.txt

    db = wired_mongo.get_db()
    tasks = "\n".join(f"- [ ] משימה ארוכה {i}" for i in range(30))
    with threads_page(admin_live_server, chromium_executable, db, viewport={"width": 700, "height": 700},
                      scrollbars=True) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=260, y=200, w=140, h=220, content=tasks)
        tp.goto(f"/boards/{board}")
        tp.page.wait_for_selector(NOTE_SEL.format(nid))
        tp.settle()
        overflow = tp.page.evaluate("(nid) => { const a = document.querySelector(`.sticky-note[data-note-id=\"${nid}\"]"
                                    " .sticky-note-actions`);"
                                    " return a.scrollWidth > a.parentElement.clientWidth; }", nid)
        assert overflow, "שורת הכפתורים אמורה לגלוש מהכותרת בפתק הצר"
        r = tp.bubbles(nid)["note"]
        radius = tp.page.evaluate("(nid) => parseFloat(getComputedStyle(document.querySelector("
                                  "`.sticky-note[data-note-id=\"${nid}\"]`)).borderTopLeftRadius)", nid)
        clip = {"x": r["left"] - 50, "y": r["top"], "width": r["width"] + 100, "height": r["height"] + 20}

        def shot():
            return Image.open(io.BytesIO(tp.page.screenshot(clip=clip))).convert("RGB")

        before = shot()
        _thread(db, nid, (USER, "שאלה", 10))
        tp.goto(f"/boards/{board}")
        row = tp.wait_bubbles(nid, 1)
        assert "is-unclipped" in row["cls"]
        assert row["note"] == r, (row["note"], r)
        after = shot()
    diff = ImageChops.difference(before, after)
    pixels = diff.load()
    # בפיקסלי CSS, יחסית לחיתוך: הפתק מתחיל 50px מימין לקצה השמאלי שלו ובראש החיתוך.
    nx0, nx1, ny1 = 50, 50 + r["width"], r["height"]
    leaks = []
    for py in range(diff.height):
        for px in range(diff.width):
            if sum(pixels[px, py]) <= 12:
                continue
            x, y = (px + 0.5) / DPR, (py + 0.5) / DPR        # מרכז הפיקסל, בפיקסלי CSS
            outside = not (nx0 <= x < nx1 and y < ny1)
            corner_y = radius if y < radius else (ny1 - radius if y >= ny1 - radius else None)
            corner = False
            if corner_y is not None and (x < nx0 + radius or x >= nx1 - radius):
                cx = nx0 + radius if x < nx0 + radius else nx1 - radius
                corner = ((x - cx) ** 2 + (y - corner_y) ** 2) ** 0.5 > radius + 0.5
            if outside or corner:
                leaks.append((round(x, 1), round(y, 1)))
    assert leaks == [], f"{len(leaks)} פיקסלים השתנו מחוץ לפתק, למשל {leaks[:10]}"


#: הפוקוס על החלונית: האם היא האלמנט הפעיל, ואיזו טבעת מצוירת סביבה.
PANEL_FOCUS_JS = """(nid) => {
  const p = document.querySelector(`.sticky-note[data-note-id="${nid}"] > [data-testid="thread-panel"]`);
  if (!p) return null;
  const cs = getComputedStyle(p);
  return {active: document.activeElement === p, visible: p.matches(':focus-visible'),
          style: cs.outlineStyle, color: cs.outlineColor, width: cs.outlineWidth};
}"""


def test_the_panel_shows_keyboard_focus_but_not_mouse_focus(wired_mongo, admin_live_server, chromium_executable):
    """החלונית מקבלת את הפוקוס כשהיא נפתחת. **במקלדת היא מסמנת אותו** — כמו כל כפתור בה — ובעכבר
    לא: פוקוס מסקריפט אחרי לחיצה אינו ``:focus-visible``. עד התיקון ``outline: none`` הסתיר אותו
    גם ממי שפתח את השרשור ב-Enter."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=200, y=260, w=420, h=260)
        tid = _thread(db, nid, (USER, "שאלה", 40))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)

        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 1)
        mouse = tp.page.evaluate(PANEL_FOCUS_JS, nid)
        assert mouse["active"] and not mouse["visible"] and mouse["style"] == "none", mouse

        tp.page.keyboard.press("Escape")                   # סוגר, והפוקוס חוזר לבועה
        poll(tp.page, "([nid, tid]) => document.activeElement === document.querySelector("
                      "`.sticky-note[data-note-id=\"${nid}\"] .sticky-threads [data-thread-id=\"${tid}\"]`)",
             "הפוקוס חזר לבועה", [nid, tid])
        tp.page.keyboard.press("Enter")
        tp.wait_panel(nid, "open", 1)
        keyboard = tp.page.evaluate(PANEL_FOCUS_JS, nid)
        assert keyboard["active"] and keyboard["visible"], keyboard
        ring = (keyboard["style"], keyboard["color"], keyboard["width"])
        assert ring == ("solid", "rgb(29, 78, 216)", "2px"), keyboard
        _assert_clean(tp)


@pytest.mark.parametrize("theme", ["dark", "rose-pine-dawn", "high-contrast"])
def test_the_panel_in_other_themes(theme, wired_mongo, admin_live_server, chromium_executable):
    """החלונית היא חלק מ"נייר" הפתק: בערכה כהה וב-Rose Pine Dawn היא נשארת כמו בעיצוב, וכללי
    הערכה על ``textarea`` אינם נוגעים בתיבה. בניגודיות גבוהה היא מצטרפת לערכה — שחור ולבן."""
    db = wired_mongo.get_db()
    db.users.update_one({"user_id": USER_ID}, {"$set": {"ui_prefs.theme": theme}}, upsert=True)
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=200, y=260, w=420, h=260)
        tid = _thread(db, nid, (USER, "שאלה", 40), (CC, "תשובה", 30))
        tp.goto(f"/boards/{board}")
        assert tp.page.evaluate("() => document.documentElement.getAttribute('data-theme')") == theme
        row = tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.panel_input(nid).click()
        panel = tp.wait_panel(nid, "open", 2)
        if theme == "high-contrast":
            assert (panel["bg"], panel["color"]) == ("rgb(0, 0, 0)", "rgb(255, 255, 255)")
            assert panel["border"] == "solid 2px rgb(255, 255, 255)"
            assert {c["bg"] for c in panel["comments"]} == {"rgb(0, 0, 0)"}
            assert panel["counter"]["color"] == "rgb(255, 255, 255)"
            # הערכה כופה ``!important`` על כל ``button`` ו-``textarea`` — והבועה היא הכפתור עצמו,
            # ולכן היא בועה שחורה עם גבול לבן (ולא קופסה של 44×44), והשדה מצטרף לערכה.
            bubble = row["slots"][0]
            assert (bubble["bg"], bubble["color"], bubble["border"]) == (
                "rgb(0, 0, 0)", "rgb(255, 255, 255)", "solid 2px rgb(255, 255, 255)")
            assert _near(bubble["rect"]["width"], PILL_W) and _near(bubble["rect"]["height"], PILL_H)
            assert (panel["input"]["bg"], panel["input"]["color"]) == ("rgb(0, 0, 0)", "rgb(255, 255, 255)")
        else:
            assert (panel["bg"], panel["color"]) == (PAPER, INK)
            assert (panel["input"]["bg"], panel["input"]["color"]) == ("rgb(255, 255, 255)", INK)
            # הפוקוס של העיצוב — גבול כהה וטבעת — ולא של הערכה: בלי מתאר, ובלי צבע הגבול שלה.
            # (העובי לא נבדק: כרומיום מעגל עובי גבול, ו-1.5px נמדד כאן 1px.)
            assert panel["input"]["focused"] and panel["input"]["outline"] == "none", panel["input"]
            border = panel["input"]["border"]
            assert border.startswith("solid ") and border.endswith("rgb(43, 63, 106)"), border
            assert panel["input"]["shadow"] == "rgba(43, 63, 106, 0.12) 0px 0px 0px 3px"
            assert [c["bg"] for c in panel["comments"]] == [AUTHOR_BG["user"], AUTHOR_BG["cc"]]
            assert row["slots"][0]["bg"] == TONES[0]
            assert row["slots"][0]["waiting"]["borderColor"] == row["surfaceBg"]
        _assert_clean(tp)


#: ניגודיות של טקסט מול הרקע שהוא יושב עליו, לפי WCAG — הצבעים מומרים ל-sRGB דרך canvas
#: (גם ``oklch``), ורקע שקוף-למחצה מורכב מעל הרקע שמתחתיו.
CONTRAST_JS = """(nid) => {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1;
  const ctx = canvas.getContext('2d', {willReadFrequently: true});
  const rgba = (color) => {
    ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = '#000'; ctx.fillStyle = color; ctx.fillRect(0, 0, 1, 1);
    const d = ctx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255];
  };
  const over = (top, under) => top.slice(0, 3).map((c, i) => c * top[3] + under[i] * (1 - top[3]));
  const lum = (rgb) => { const f = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
                         return 0.2126 * f(rgb[0]) + 0.7152 * f(rgb[1]) + 0.0722 * f(rgb[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  // הרקע האפקטיבי: עולים באבות עד רקע אטום, ומרכיבים בדרך את מה שקוף-למחצה.
  const background = (el) => {
    const layers = [];
    for (let e = el; e; e = e.parentElement) {
      const c = rgba(getComputedStyle(e).backgroundColor);
      if (c[3] > 0) layers.push(c);
      if (c[3] >= 1) break;
    }
    let base = [255, 255, 255];
    for (const layer of layers.reverse()) base = over(layer, base);
    return base;
  };
  const note = document.querySelector(`.sticky-note[data-note-id="${nid}"]`);
  const out = [];
  const check = (what, el, color) => {
    if (!el) return;
    const fg = over(rgba(color || getComputedStyle(el).color), background(el));
    out.push([what, Math.round(ratio(fg, background(el)) * 100) / 100]);
  };
  const p = note.querySelector(':scope > [data-testid="thread-panel"]');
  if (p) {
    for (const sel of ['.sticky-thread-title', '.sticky-thread-meta', '.sticky-thread-counter', '.sticky-thread-hint',
                       '.sticky-thread-resolved-label', '.sticky-thread-resolved-count', '.sticky-thread-status']) {
      check(sel, p.querySelector(sel));
    }
    for (const c of p.querySelectorAll('.sticky-thread-comment')) {
      const tone = c.dataset.authorTone;
      for (const sel of ['.sticky-thread-author', '.sticky-thread-working-on', '.sticky-thread-time',
                         '.sticky-thread-comment-body', '.sticky-thread-blocked-text']) {
        check(`${tone} ${sel}`, c.querySelector(sel));
      }
    }
    const input = p.querySelector('.sticky-thread-composer .sticky-thread-input');
    if (!input.value) check('placeholder', input, getComputedStyle(input, '::placeholder').color);
    // עריכה ומחיקה של תגובה: "נערכה", "התגובה נמחקה", "למחוק?" וכפתוריה, ותיבת העריכה — והאייקונים, כטקסט.
    for (const sel of ['.sticky-thread-edited', '.sticky-thread-confirm-label', '.sticky-thread-confirm-cancel',
                       '.sticky-thread-confirm-delete', '.sticky-thread-edit-cancel', '.sticky-thread-edit-save']) {
      check(sel, p.querySelector(sel));
    }
    check('deleted', p.querySelector('.sticky-thread-comment.is-deleted'));
    check('edit-counter', p.querySelector('.sticky-thread-editor .sticky-thread-counter'));
    for (const b of p.querySelectorAll('.sticky-thread-action:not(:disabled)')) {
      check(`action ${b.dataset.action} on ${b.closest('.sticky-thread-comment').dataset.authorTone}`, b);
    }
  }
  const menu = note.querySelector(':scope > .sticky-thread-menu');
  if (menu) {
    for (const m of menu.querySelectorAll('.sticky-thread-menu-name, .sticky-thread-menu-meta')) check(m.className, m);
  }
  return out;
}"""


def test_text_in_the_panel_is_readable(wired_mongo, admin_live_server, chromium_executable):
    """כל טקסט בחלונית וברשימה עומד ב-4.5:1 מול הרקע שהוא יושב עליו (WCAG 1.4.3) — גם על כרטיס
    התגובה הצבעוני של כל כותב. **כאן העמוד סוטה מהעיצוב בכוונה:** הזמן, המונה, "N תגובות"
    וה-placeholder נמדדו בעיצוב 3.0–4.2 (ראו ההערה בראש סעיף השרשורים ב-``sticky-notes.css``)."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=400, y=240, w=260, h=230)
        t1 = _thread(db, nid, (USER, "שאלה", 30), (CC, "תשובה", 29), (CLAUDE, "סקירה", 28), (GEMINI, "נגישות", 27),
                     (CURSOR, "עוד", 26), (NAMELESS, "ועוד", 25))
        t2 = _thread(db, nid, (USER, "א", 24), resolved_by=(CC, 23))
        later = [_thread(db, nid, (USER, f"שרשור {k + 3}", 20 - k)) for k in range(4)]  # שישה בפתק של 260 — שניים ב-"+N"
        coll = db[nt.NOTE_THREADS_COLLECTION]
        mine = _comment_ids(db, t1)[0]
        assert nt.edit_comment(coll, user_id=USER_ID, note_id=nid, thread_id=t1, comment_id=mine, body="שאלה, ערוכה")["ok"]
        assert nt.delete_comment(coll, user_id=USER_ID, note_id=nid, thread_id=later[0],
                                 comment_id=_comment_ids(db, later[0])[0])["ok"]       # "התגובה נמחקה"
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 5)
        measured = []
        tp.bubble(nid, t1).click()
        tp.wait_panel(nid, "open", 6)
        measured += tp.page.evaluate(CONTRAST_JS, nid)
        theirs = _comment_ids(db, t1)[1]
        tp.comment_action(nid, theirs, "delete").click()             # "למחוק?" על הכרטיס של CC
        tp.wait_comments(nid, lambda cs: cs[1]["confirm"] is not None, "השאלה")
        measured += tp.page.evaluate(CONTRAST_JS, nid)
        tp.page.keyboard.press("Escape")
        tp.comment_action(nid, mine, "edit").click()                 # תיבת העריכה על הכרטיס של המשתמש
        tp.wait_comments(nid, lambda cs: cs[0]["editor"] is not None, "העריכה")
        measured += tp.page.evaluate(CONTRAST_JS, nid)
        tp.comment(nid, mine).get_by_role("button", name="ביטול", exact=True).click()
        tp.bubble(nid, later[0]).click()
        tp.wait_comments(nid, lambda cs: len(cs) == 1 and cs[0]["deleted"], '"התגובה נמחקה"')
        measured += tp.page.evaluate(CONTRAST_JS, nid)
        tp.bubble(nid, t2).click()
        tp.wait_panel(nid, "resolved", 0)
        measured += tp.page.evaluate(CONTRAST_JS, nid)
        tp.panel_button(nid, "סגירת השרשור").click()
        tp.bubble(nid, "more").click()
        tp.page.wait_for_selector(".sticky-thread-menu")
        measured += tp.page.evaluate(CONTRAST_JS, nid)
    names = {name for name, _ in measured}
    for expected in ("placeholder", ".sticky-thread-counter", ".sticky-thread-resolved-count",
                     "user .sticky-thread-time", "agent .sticky-thread-time", "sticky-thread-menu-meta",
                     ".sticky-thread-edited", ".sticky-thread-confirm-label", ".sticky-thread-confirm-cancel",
                     ".sticky-thread-confirm-delete", ".sticky-thread-edit-cancel", ".sticky-thread-edit-save",
                     "deleted", "edit-counter", "action edit on user", "action copy on cc", "action delete on agent"):
        assert expected in names, (expected, sorted(names))
    low = [(name, value) for name, value in measured if value < 4.5]
    assert low == [], f"טקסט מתחת ל-4.5:1: {low}"


# --- עריכה, העתקה ומחיקה של תגובה -----------------------------------------------------------
#
# הכפתורים והמצבים — ``_buildCommentActions``, ``_startCommentEdit``, ``_askDeleteComment`` ב-``sticky-notes.js``.
# ההכרעות של המשתמש: האייקונים גלויים תמיד, בתחתית התגובה בצד הסוף, ובסדר עריכה · העתקה · מחיקה מימין
# לשמאל; עריכה רק לתגובה שלו; "· נערכה" אחרי הזמן; "התגובה נמחקה" במקום התגובה היחידה, ו-0 בבועה.


def _comment_ids(db, tid):
    return [c["id"] for c in _doc(db, tid)["comments"]]


def test_comment_actions_follow_who_wrote_and_have_44_hit_areas_without_overlap(
        wired_mongo, admin_live_server, chromium_executable):
    """תגובה של המשתמש: עריכה · העתקה · מחיקה, מימין לשמאל; תגובה של סוכן: העתקה · מחיקה — **באותו מקום**
    כמו אצל המשתמש, כי העיפרון הוא הפנימי. כל כפתור 32×32, ושטח הלחיצה 44×44 בלי חפיפה בין שכנים, ולא
    על השורה האחרונה של הגוף. "הצגת הכול" יושב באותה שורה, בצד ההתחלה."""
    db = wired_mongo.get_db()
    # **עמוד גבוה, כדי שהתגובות ייכנסו בלי גלילה:** כרטיס שמתחת לקצה הגלוי של הרשימה מוסתר מתחת לתיבת הכתיבה,
    # וגלילה יזומה אליו מזיזה גם את הלוח ואת החלונית — ואז המלבנים שנמדדו אינם המלבנים שנבדקים.
    with threads_page(admin_live_server, chromium_executable, db, viewport={"width": 1280, "height": 1100}) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=240)
        tid = _thread(db, nid, (USER, "שאלה [עם קישור](https://example.com)", 30), (CC, LONG_TEXT, 20))
        mine, theirs = _comment_ids(db, tid)
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)
        comments = tp.wait_comments(nid, lambda cs: cs[1]["more"] is not None, '"הצגת הכול" בתגובה הארוכה')
        user_c, agent_c = comments
        assert tp.note(nid).locator(".sticky-thread-body").evaluate("(b) => b.scrollHeight <= b.clientHeight + 1"), \
            "בקרה: הרשימה אינה נגללת, ולכן כל שורות האייקונים גלויות"

        assert [a["action"] for a in user_c["actions"]] == ["edit", "copy", "delete"]
        assert [a["label"] for a in user_c["actions"]] == ["עריכת התגובה", "העתקת התגובה", "מחיקת התגובה"]
        assert [a["action"] for a in agent_c["actions"]] == ["copy", "delete"], "אין עיפרון בתגובה של סוכן"
        lefts = [a["rect"]["left"] for a in user_c["actions"]]
        assert lefts == sorted(lefts, reverse=True), "מימין לשמאל: עריכה, העתקה, מחיקה"
        for a, b in zip(user_c["actions"][1:], agent_c["actions"]):
            assert _near(a["rect"]["left"], b["rect"]["left"]), "העתקה ומחיקה באותו מקום בשתי התגובות"
        for a in user_c["actions"] + agent_c["actions"]:
            assert _near(a["rect"]["width"], 32) and _near(a["rect"]["height"], 32), a
        assert agent_c["more"]["inFoot"] and agent_c["more"]["rect"]["right"] > agent_c["actions"][0]["rect"]["right"], \
            '"הצגת הכול" בשורה של האייקונים, בצד ההתחלה (מימין)'

        # שטח לחיצה: 44×44 סביב המרכז, ונוגע בשכן בלי לחפוף. בדיקת הפגיעה של כרומיום מעגלת לפיקסלים
        # שלמים, ולכן הנקודות קצת בתוך הגבול, וגבול בין שכנים בחצי פיקסל (כמו בבועות).
        for c in (user_c, agent_c):
            for a in c["actions"]:
                cx = _center_x(a["rect"])
                cy = (a["rect"]["top"] + a["rect"]["bottom"]) / 2
                for dx in (-20.5, 20.5):
                    for dy in (-20.5, 20.5):
                        assert tp.action_hit(cx + dx, cy + dy) == f"{c['id']}:{a['action']}", (
                            f"{a['action']} ({dx}, {dy}): button {a['rect']['top']:.1f}-{a['rect']['bottom']:.1f}, "
                            f"foot {c['foot']['top']:.1f}-{c['foot']['bottom']:.1f}, body bottom {c['body']['bottom']:.1f}")
            for a, b in zip(c["actions"], c["actions"][1:]):
                boundary = a["rect"]["left"] - 6                       # 12px בין הכפתורים: 6 לכל צד
                mid = (a["rect"]["top"] + a["rect"]["bottom"]) / 2
                assert tp.action_hit(boundary + 0.5, mid) == f"{c['id']}:{a['action']}"
                assert tp.action_hit(boundary - 0.5, mid) == f"{c['id']}:{b['action']}"
        # השורה האחרונה של הגוף אינה בשטח הלחיצה של האייקון שמתחתיה.
        copy = user_c["actions"][1]
        assert tp.action_hit(_center_x(copy["rect"]), user_c["body"]["bottom"] - 1.5) == "body"
        _assert_clean(tp)


#: מראה של אייקון ושל תיבת העריכה, כפי שהם מצוירים.
ACTION_STYLE_JS = """([nid, cid]) => {
  const c = document.querySelector(`.sticky-note[data-note-id="${nid}"] .sticky-thread-comment[data-comment-id="${cid}"]`);
  const style = (el) => { if (!el) return null; const cs = getComputedStyle(el); const r = el.getBoundingClientRect();
    return {bg: cs.backgroundColor, color: cs.color, border: `${cs.borderTopStyle} ${cs.borderTopWidth} ${cs.borderTopColor}`,
            outline: cs.outlineStyle, shadow: cs.boxShadow, width: r.width, height: r.height}; };
  const ed = document.querySelector(`.sticky-note[data-note-id="${nid}"] .sticky-thread-edit-input`);
  return {copy: style(c && c.querySelector('[data-action="copy"]')), edit: style(c && c.querySelector('[data-action="edit"]')),
          editor: ed && ed.isConnected ? Object.assign(style(ed), {focused: document.activeElement === ed}) : null};
}"""


@pytest.mark.parametrize("theme", ["dark", "rose-pine-dawn", "high-contrast"])
def test_comment_actions_and_the_editor_in_other_themes(theme, wired_mongo, admin_live_server, chromium_executable):
    """בערכה כהה וב-Rose Pine Dawn החלונית נשארת "נייר": האייקונים בגוון העמום, ותיבת העריכה — שנושאת גם את
    ``sticky-thread-input`` — מקבלת את הכללים של תיבת הכתיבה ולא את כללי הערכה על ``textarea``. בניגודיות
    גבוהה הכפתורים מצטרפים לערכה (שחור, גבול לבן), עיפרון מושבת מקווקו, וחיווי ההעתקה צהוב."""
    db = wired_mongo.get_db()
    db.users.update_one({"user_id": USER_ID}, {"$set": {"ui_prefs.theme": theme}}, upsert=True)
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        tp.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=admin_live_server.base_url)
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=240)
        tid = _thread(db, nid, (USER, "ראשונה", 30), (USER, "שנייה", 20))
        first, second = _comment_ids(db, tid)
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)
        tp.comment_action(nid, first, "edit").click()
        tp.wait_comments(nid, lambda cs: cs[0]["editor"] is not None and cs[1]["actions"][0]["disabled"],
                         "עריכה בראשונה — העיפרון של השנייה מושבת")
        seen = tp.page.evaluate(ACTION_STYLE_JS, [nid, second])
        editor = seen["editor"]
        assert editor["focused"]
        if theme == "high-contrast":
            assert (seen["copy"]["bg"], seen["copy"]["border"]) == ("rgb(0, 0, 0)", "solid 2px rgb(255, 255, 255)")
            assert _near(seen["copy"]["width"], 32) and _near(seen["copy"]["height"], 32), "כפתור, ולא קופסה של 44"
            assert seen["edit"]["border"] == "dashed 2px rgb(255, 255, 255)" and seen["edit"]["color"] == "rgb(208, 208, 208)"
            assert (editor["bg"], editor["color"]) == ("rgb(0, 0, 0)", "rgb(255, 255, 255)")
            tp.comment_action(nid, second, "copy").click()
            poll(tp.page, f"""() => {{ const b = document.querySelector('.sticky-thread-comment[data-comment-id="{second}"] '
                    + '[data-action="copy"]'); return {{ok: getComputedStyle(b).borderTopColor === 'rgb(255, 255, 0)'}}; }}""",
                 "חיווי ההעתקה בגבול צהוב")
        else:
            assert seen["copy"]["color"] == MUTED and seen["copy"]["bg"] == "rgba(0, 0, 0, 0)"
            assert (editor["bg"], editor["color"], editor["outline"]) == ("rgb(255, 255, 255)", INK, "none"), editor
            assert editor["border"].startswith("solid ") and editor["border"].endswith("rgb(43, 63, 106)"), editor
            assert editor["shadow"] == "rgba(43, 63, 106, 0.12) 0px 0px 0px 3px"
        _assert_clean(tp)


def test_copy_copies_the_markdown_source_and_flashes_like_the_note_copy(
        wired_mongo, admin_live_server, chromium_executable):
    """העתקה מעתיקה את הטקסט המקורי — ה-Markdown כפי שנשמר — ולא את התצוגה המעוצבת, והכפתור מקבל את
    החיווי של כפתור ההעתקה של הפתק (``is-copy-done``, אותו כלל CSS)."""
    db = wired_mongo.get_db()
    source = "**מודגש** ו-`קוד` ו-[קישור](https://example.com)\n- פריט"
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        tp.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=admin_live_server.base_url)
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=240)
        tid = _thread(db, nid, (CC, source, 10))
        (cid,) = _comment_ids(db, tid)
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 1)
        rendered = tp.comments(nid)[0]["text"]
        assert "**" not in rendered, "בקרה: התצוגה מעוצבת, ולכן שונה מהמקור"

        tp.comment_action(nid, cid, "copy").click()

        # העכבר נשאר על הכפתור אחרי הלחיצה — והירוק נראה גם כך (הריחוף אינו חל בזמן החיווי). הרקע נבדק
        # כשהמעבר (``transition``, ‏0.18 שניות) נגמר: #d1fae5, כמו ⧉ של הפתק.
        poll(tp.page, f"""() => {{ const b = document.querySelector('.sticky-thread-comment[data-comment-id="{cid}"]'
                + ' [data-action="copy"]'); const bg = b && getComputedStyle(b).backgroundColor;
                return {{ok: !!b && b.classList.contains('is-copy-done') && bg === 'rgb(209, 250, 229)', bg}}; }}""",
             "חיווי הצלחה ירוק על כפתור ההעתקה")
        assert tp.page.evaluate("() => navigator.clipboard.readText()") == source
        _assert_clean(tp)


def test_editing_in_place_saves_marks_edited_and_moves_nothing(wired_mongo, admin_live_server, chromium_executable):
    """העיפרון הופך את הטקסט לתיבה בתוך התגובה עצמה, עם המונה והתקרה של תגובה חדשה. "שמירה" כותבת למסד,
    ומה שמוצג הוא מה שנשמר, עם "· נערכה" אחרי הזמן. **עריכה אינה פעילות:** סדר הבועות, "מחכה לך",
    ``last_at`` ו-``last_author_kind`` לא זזים."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=240)
        t1 = _thread(db, nid, (USER, "שאלה **מודגשת**", 30), (CC, "תשובה", 20))
        t2 = _thread(db, nid, (USER, "שרשור אחר", 10))
        mine, _theirs = _comment_ids(db, t1)
        before = _doc(db, t1)
        tp.goto(f"/boards/{board}")
        row = tp.wait_bubbles(nid, 2)
        tp.bubble(nid, t1).click()
        tp.wait_panel(nid, "open", 2)

        tp.comment_action(nid, mine, "edit").click()

        comments = tp.wait_comments(nid, lambda cs: cs[0]["editor"] is not None, "תיבת העריכה בתגובה הראשונה")
        editor = comments[0]["editor"]
        assert comments[0]["editing"] and comments[0]["actions"] == [], "בעריכה התיבה מחליפה את האייקונים"
        assert editor["value"] == "שאלה **מודגשת**" and editor["focused"]
        assert editor["counter"] == f"{len('שאלה **מודגשת**')} / {COMMENT_CAP:,}"
        assert editor["buttons"] == [["ביטול", False], ["שמירה", False]]
        tp.page.keyboard.press("Control+A")
        tp.page.keyboard.type("שאלה מתוקנת 🙂")
        assert tp.comments(nid)[0]["editor"]["counter"] == f"{len('שאלה מתוקנת 🙂')} / {COMMENT_CAP:,}", \
            "המונה סופר נקודות קוד — אימוג'י הוא תו אחד"
        tp.comment(nid, mine).get_by_role("button", name="שמירה", exact=True).click()

        doc = _wait_doc(db, t1, lambda d: d["comments"][0]["body"] == "שאלה מתוקנת 🙂", "הגוף הערוך במסד", tp, nid)
        assert doc["comments"][0]["edited_at"] is not None
        assert (doc["last_at"], doc["last_author_kind"], doc["status"]) == (
            before["last_at"], before["last_author_kind"], before["status"])
        comments = tp.wait_comments(nid, lambda cs: cs[0]["editor"] is None, "יציאה מהעריכה")
        assert comments[0]["text"] == "שאלה מתוקנת 🙂" and comments[0]["edited"] == "· נערכה"
        assert comments[0]["editedTitle"].startswith("נערכה"), comments[0]["editedTitle"]
        assert [a["focused"] for a in comments[0]["actions"]] == [True, False, False], "הפוקוס חוזר לעיפרון"
        after = tp.bubbles(nid)
        assert [s["id"] for s in after["slots"]] == [t1, t2] == [s["id"] for s in row["slots"]]
        assert after["slots"][0]["waiting"] is not None, "עדיין מחכה לך — העריכה אינה תגובה חדשה"
        assert after["slots"][0]["text"] == "2"
        _assert_clean(tp)


def test_an_edit_survives_a_rerender_and_closing_the_panel(wired_mongo, admin_live_server, chromium_executable):
    """**מצב העריכה והטקסט חיים מחוץ ל-DOM.** רשימת התגובות נבנית מחדש בכל עדכון — כאן תשובה שנשלחה
    מתיבת הכתיבה וחוזרת מהשרת בזמן שעורכים — והתיבה נשארת עם מה שהוקלד, עם הפוקוס ומיקום הסמן. סגירה
    ופתיחה מחדש מחזירות את העריכה מהטיוטה; "ביטול" מוחק אותה."""
    db = wired_mongo.get_db()
    held = []

    def route(r):
        if urlsplit(r.request.url).hostname != "127.0.0.1":
            r.abort()
        elif r.request.method == "POST" and r.request.url.endswith("/comments"):
            held.append(r)                       # התשובה מתיבת הכתיבה מחכה עד שהבדיקה משחררת אותה
        else:
            r.continue_()

    with threads_page(admin_live_server, chromium_executable, db, route=route) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=240)
        tid = _thread(db, nid, (USER, "טקסט מקורי", 30), (CC, "תשובה", 20))
        mine, _theirs = _comment_ids(db, tid)
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)
        tp.panel_input(nid).fill("תשובה מהתיבה")
        tp.panel_button(nid, "שליחה").click()
        deadline = time.monotonic() + WAIT_S
        while not held and time.monotonic() < deadline:
            tp.page.wait_for_timeout(20)
        assert held, "התשובה לא נשלחה"

        tp.comment_action(nid, mine, "edit").click()
        tp.wait_comments(nid, lambda cs: cs[0]["editor"] is not None and cs[0]["editor"]["focused"], "עריכה")
        tp.page.keyboard.type(" — נוסף")
        tp.page.keyboard.press("ArrowLeft")
        tp.page.keyboard.press("ArrowLeft")
        typed = tp.comments(nid)[0]["editor"]
        assert typed["value"] == "טקסט מקורי — נוסף"
        held.pop().continue_()                  # התשובה חוזרת — והחלונית נבנית מחדש

        comments = tp.wait_comments(nid, lambda cs: len(cs) == 3, "התשובה שנשלחה מוצגת")
        editor = comments[0]["editor"]
        assert editor is not None, "העריכה לא נעלמה ברינדור"
        assert (editor["value"], editor["focused"], editor["selection"]) == (
            "טקסט מקורי — נוסף", True, typed["selection"]), editor

        tp.panel_button(nid, "סגירת השרשור").click()
        poll(tp.page, f"""() => ({{ok: !document.querySelector('.sticky-note[data-note-id="{nid}"] > '
                + '[data-testid="thread-panel"]')}})""", "החלונית נסגרה")
        tp.bubble(nid, tid).click()
        comments = tp.wait_comments(nid, lambda cs: len(cs) == 3 and cs[0]["editor"] is not None,
                                    "העריכה חוזרת מהטיוטה בפתיחה מחדש")
        assert comments[0]["editor"]["value"] == "טקסט מקורי — נוסף"
        assert _doc(db, tid)["comments"][0]["body"] == "טקסט מקורי", "שום דבר לא נשמר בלי שמירה"

        tp.comment(nid, mine).get_by_role("button", name="ביטול", exact=True).click()
        comments = tp.wait_comments(nid, lambda cs: cs[0]["editor"] is None, "ביטול")
        assert comments[0]["text"] == "טקסט מקורי" and comments[0]["edited"] is None
        tp.panel_button(nid, "סגירת השרשור").click()
        tp.bubble(nid, tid).click()
        comments = tp.wait_comments(nid, lambda cs: len(cs) == 3, "פתיחה אחרי ביטול")
        assert comments[0]["editor"] is None, "אחרי ביטול אין טיוטה שחוזרת"
        _assert_clean(tp)


def test_deleting_asks_first_grows_from_the_trash_and_removes_what_the_server_removed(
        wired_mongo, admin_live_server, chromium_executable):
    """הפח מחליף את האייקונים בשאלה "למחוק?" — שצומחת מתוך הפח (``AnimUtils.morphFromRect``, ``morph-tooltip``),
    והפוקוס עובר ל"ביטול". Escape ו"ביטול" מחזירים את האייקונים ולא כותבים כלום. "מחיקה" של תגובת סוכן מורידה
    אותה מהמסד ומהחלונית, והשרשור כבר אינו מחכה לך. ובלי תנועה למי שביקש פחות תנועה."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=240)
        tid = _thread(db, nid, (USER, "שלי", 30), (CC, "של סוכן", 20), (CC, "עוד של סוכן", 10))
        mine, theirs, last = _comment_ids(db, tid)
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 3)
        tp.page.evaluate("""() => { const AU = window.AnimUtils; const orig = AU.morphFromRect; window.__morphs = [];
            AU.morphFromRect = (el, from, r, t) => { const a = orig(el, from, r, t);
              window.__morphs.push({cls: el.className, from: {left: from.left, top: from.top, width: from.width},
                                    timing: t, animated: !!a}); return a; }; }""")
        trash = tp.comments(nid)[1]["actions"][1]
        assert trash["action"] == "delete"

        tp.comment_action(nid, theirs, "delete").click()

        comments = tp.wait_comments(nid, lambda cs: cs[1]["confirm"] is not None, 'השאלה "למחוק?"')
        assert comments[1]["actions"] == [] and comments[1]["confirm"]["label"] == "למחוק?"
        assert comments[1]["confirm"]["buttons"] == [["ביטול", False], ["מחיקה", False]]
        assert comments[1]["confirm"]["focused"] == "ביטול", "הפוקוס על הבחירה הבטוחה"
        morphs = tp.page.evaluate("() => window.__morphs")
        assert len(morphs) == 1 and morphs[0]["cls"] == "sticky-thread-confirm" and morphs[0]["animated"], morphs
        assert _near(morphs[0]["from"]["left"], trash["rect"]["left"]) and _near(morphs[0]["from"]["width"], 32)
        assert morphs[0]["timing"] == tp.page.evaluate("() => window.AnimUtils.MOTION.commentConfirm")

        tp.page.keyboard.press("Escape")
        comments = tp.wait_comments(nid, lambda cs: cs[1]["confirm"] is None, "Escape מבטל")
        assert tp.panel(nid)["open"], "Escape בשאלה אינו סוגר את החלונית"
        assert [a["focused"] for a in comments[1]["actions"]] == [False, True], "הפוקוס חוזר לפח"
        tp.comment_action(nid, theirs, "delete").click()
        tp.comment(nid, theirs).get_by_role("button", name="ביטול", exact=True).click()
        tp.wait_comments(nid, lambda cs: cs[1]["confirm"] is None, '"ביטול"')
        assert _comment_ids(db, tid) == [mine, theirs, last], "שום דבר לא נמחק"

        tp.comment_action(nid, last, "delete").click()
        tp.comment(nid, last).get_by_role("button", name="מחיקה", exact=True).click()
        _wait_doc(db, tid, lambda d: [c["id"] for c in d["comments"]] == [mine, theirs], "התגובה האחרונה נמחקה", tp, nid)
        comments = tp.wait_comments(nid, lambda cs: len(cs) == 2, "התגובה ירדה מהחלונית")
        assert [c["id"] for c in comments] == [mine, theirs]
        row = tp.wait_bubbles(nid, 1)
        assert row["slots"][0]["text"] == "2" and row["slots"][0]["waiting"] is not None

        tp.page.emulate_media(reduced_motion="reduce")
        tp.comment_action(nid, theirs, "delete").click()
        tp.wait_comments(nid, lambda cs: cs[1]["confirm"] is not None, "שאלה בלי תנועה")
        assert tp.page.evaluate("() => window.__morphs.at(-1).animated") is False
        tp.comment(nid, theirs).get_by_role("button", name="מחיקה", exact=True).click()
        _wait_doc(db, tid, lambda d: [c["id"] for c in d["comments"]] == [mine], "גם התגובה של הסוכן נמחקה", tp, nid)
        row = tp.wait_bubbles(nid, 1)
        poll(tp.page, f"""() => {{ const w = document.querySelector('.sticky-note[data-note-id="{nid}"] .sticky-thread-waiting');
                return {{ok: !w}}; }}""", 'בלי "מחכה לך" — התגובה של המשתמש אחרונה')
        _assert_clean(tp)


def test_deleting_the_only_comment_leaves_deleted_and_the_bubble_shows_zero(
        wired_mongo, admin_live_server, chromium_executable):
    """התגובה היחידה ← "התגובה נמחקה", בלי כותב ובלי אייקונים. השרשור נשאר במספרו, הבועה מציגה 0 (הכרעת
    המשתמש), ונקודת "מחכה לך" יורדת — שרשור כזה אינו מחכה לאף אחד."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=240)
        t1 = _thread(db, nid, (USER, "שרשור ראשון", 40))
        t2 = _thread(db, nid, (CC, "שאלה של סוכן", 30))
        (only,) = _comment_ids(db, t2)
        tp.goto(f"/boards/{board}")
        row = tp.wait_bubbles(nid, 2)
        assert row["slots"][1]["waiting"] is not None and row["slots"][1]["text"] == "1"
        tp.bubble(nid, t2).click()
        tp.wait_panel(nid, "open", 1)

        tp.comment_action(nid, only, "delete").click()
        tp.comment(nid, only).get_by_role("button", name="מחיקה", exact=True).click()

        doc = _wait_doc(db, t2, lambda d: nt.is_deleted_comment(d["comments"][0]), '"התגובה נמחקה" במסד', tp, nid)
        assert doc["comments"][0].keys() == {"id", "created_at", "deleted_at"}
        comments = tp.wait_comments(nid, lambda cs: cs[0]["deleted"], '"התגובה נמחקה" בחלונית')
        assert comments == [dict(comments[0], text="התגובה נמחקה", actions=[], confirm=None, editor=None)]
        assert tp.panel(nid)["meta"] == "· 0 תגובות"
        row = tp.wait_bubbles(nid, 2)
        assert [s["id"] for s in row["slots"]] == [t1, t2], "המספרים לא זזו"
        assert row["slots"][1]["text"] == "0" and row["slots"][1]["waiting"] is None
        assert row["slots"][1]["label"] == "שרשור 2 · 0 תגובות"
        tp.goto(f"/boards/{board}")                                   # מה שהשרת שולח ברשימת הפתקים
        row = tp.wait_bubbles(nid, 2)
        assert row["slots"][1]["text"] == "0" and row["slots"][1]["waiting"] is None
        _assert_clean(tp)


def test_editing_in_a_resolved_thread_keeps_it_resolved(wired_mongo, admin_live_server, chromium_executable):
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=240)
        tid = _thread(db, nid, (USER, "לפני", 30), resolved_by=(USER, 20))
        (mine,) = _comment_ids(db, tid)
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "resolved", 0)
        tp.note(nid).locator(".sticky-thread-resolved-row").click()
        tp.comment_action(nid, mine, "edit").click()
        tp.page.keyboard.press("Control+A")
        tp.page.keyboard.type("אחרי")
        tp.comment(nid, mine).get_by_role("button", name="שמירה", exact=True).click()

        doc = _wait_doc(db, tid, lambda d: d["comments"][0]["body"] == "אחרי", "הגוף הערוך במסד", tp, nid)
        assert doc["status"] == "resolved" and doc["resolved_by"] is not None
        assert tp.wait_panel(nid, "resolved")["state"] == "resolved"
        _assert_clean(tp)


def test_asking_to_delete_keeps_a_long_thread_where_it_was(wired_mongo, admin_live_server, chromium_executable):
    """רשימת התגובות נבנית מאפס בכל רינדור, ו"למחוק?" של התגובה האחרונה חייב להישאר בעין. **זו שמירה על
    התנהגות, ולא בדיקה של תיקון:** הניקוי והבנייה ב-``_renderThreadPanel`` קורים באותה משימה בלי מדידה ביניהם,
    ולכן הדפדפן אינו מאפס את הגלילה — נמדד ב-4.12.2026: הבדיקה עוברת גם כשמסירים שחזור יזום של ``scrollTop``.
    מדידה שתתווסף בין הניקוי לבנייה תקפיץ את הרשימה לראש, וכאן זה ייתפס."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=240)
        tid = _thread(db, nid, *[(USER if i % 2 else CC, f"תגובה מספר {i}\n" * 3, 60 - i) for i in range(10)])
        last = _comment_ids(db, tid)[-1]
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 10)
        body = tp.note(nid).locator(".sticky-thread-body")
        scrolled = body.evaluate("(b) => { b.scrollTop = b.scrollHeight; return b.scrollTop; }")
        assert scrolled > 200, "בקרה: הרשימה באמת נגללת"

        tp.comment_action(nid, last, "delete").click()

        tp.wait_comments(nid, lambda cs: cs[-1]["confirm"] is not None, 'השאלה "למחוק?" על האחרונה')
        assert abs(body.evaluate("(b) => b.scrollTop") - scrolled) <= 1
        box = body.evaluate("(b) => { const r = b.getBoundingClientRect(); return {top: r.top, bottom: r.bottom}; }")
        confirm = tp.comments(nid)[-1]["confirm"]["rect"]
        assert box["top"] <= confirm["top"] and confirm["bottom"] <= box["bottom"] + 1, (box, confirm)
        _assert_clean(tp)


def test_an_edit_of_a_comment_deleted_elsewhere_moves_the_text_to_the_reply_box(
        wired_mongo, admin_live_server, chromium_executable):
    """התגובה נמחקה (מלשונית אחרת) בזמן שעורכים אותה: "שמירה" מקבלת ``comment_not_found``, ההודעה מוצגת,
    השרשור נטען מחדש — ומה שהוקלד עובר לתיבת התשובה (הכרעת המשתמש), ולא נעלם עם התגובה."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=240)
        tid = _thread(db, nid, (USER, "תגובה שתימחק", 30), (CC, "נשארת", 20))
        mine, _theirs = _comment_ids(db, tid)
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)
        tp.comment_action(nid, mine, "edit").click()
        tp.page.keyboard.press("Control+A")
        tp.page.keyboard.type("טיוטה חשובה")
        assert nt.delete_comment(db[nt.NOTE_THREADS_COLLECTION], user_id=USER_ID, note_id=nid, thread_id=tid,
                                 comment_id=mine)["removed"] is True

        tp.comment(nid, mine).get_by_role("button", name="שמירה", exact=True).click()

        comments = tp.wait_comments(nid, lambda cs: len(cs) == 1, "השרשור נטען מחדש בלי התגובה")
        assert comments[0]["text"] == "נשארת" and all(c["editor"] is None for c in comments)
        panel = tp.panel(nid)
        assert panel["error"] == "התגובה הזו כבר לא קיימת."
        assert panel["input"]["value"] == "טיוטה חשובה"
        _assert_clean(tp)


def test_after_a_delete_and_an_answer_elsewhere_a_write_shows_the_thread_as_stored(
        wired_mongo, admin_live_server, chromium_executable):
    """**אותו מספר תגובות אינו אותן תגובות** (ממצא של Codex ב-PR #3769). החלונית נטענה עם [שלי, של סוכן].
    מחוץ לחלונית — לשונית אחרת מוחקת את תגובת הסוכן, וסוכן עונה תגובה חדשה: שוב שתיים. ואז המשתמש עורך את
    שלו. כשההתאמה הייתה לפי מספר התגובות, התשובה נראתה תואמת, והחלונית הציגה את התגובה שנמחקה ולא את
    החדשה. לפי הגרסה — היא עלתה בשלוש ולא באחת — והשרשור נטען מהמסד. ואותו דבר אחרי תשובה מתיבת הכתיבה,
    המסלול השני של ההתאמה (``_sendThreadAction``)."""
    db = wired_mongo.get_db()
    coll = db[nt.NOTE_THREADS_COLLECTION]
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=240)
        tid = _thread(db, nid, (USER, "שלי", 30), (CC, "של סוכן", 20))
        mine, theirs = _comment_ids(db, tid)
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)

        assert nt.delete_comment(coll, user_id=USER_ID, note_id=nid, thread_id=tid, comment_id=theirs)["removed"]
        fresh = nt.add_comment(coll, user_id=USER_ID, note_id=nid, thread_id=tid, author=CC, body="חדשה של סוכן")
        assert [c["text"] for c in tp.comments(nid)] == ["שלי", "של סוכן"], "בקרה: החלונית עוד לא יודעת"

        tp.comment_action(nid, mine, "edit").click()
        tp.wait_comments(nid, lambda cs: cs[0]["editor"] is not None, "תיבת העריכה")
        tp.page.keyboard.press("Control+A")
        tp.page.keyboard.type("שלי, מתוקנת")
        tp.comment(nid, mine).get_by_role("button", name="שמירה", exact=True).click()

        _wait_doc(db, tid, lambda d: d["comments"][0]["body"] == "שלי, מתוקנת", "העריכה במסד", tp, nid)
        comments = tp.wait_comments(nid, lambda cs: [c["id"] for c in cs] == [mine, fresh["comment_id"]],
                                    "השרשור כפי שבמסד — בלי התגובה שנמחקה, עם החדשה")
        assert [c["text"] for c in comments] == ["שלי, מתוקנת", "חדשה של סוכן"]

        # המסלול השני: שוב מחיקה ותגובה חדשה מחוץ לחלונית — שוב שתיים — ואז "שליחה" מתיבת הכתיבה.
        assert nt.delete_comment(coll, user_id=USER_ID, note_id=nid, thread_id=tid,
                                 comment_id=fresh["comment_id"])["removed"]
        newer = nt.add_comment(coll, user_id=USER_ID, note_id=nid, thread_id=tid, author=CC, body="ועוד אחת")
        tp.panel_input(nid).fill("התשובה שלי")
        tp.panel_button(nid, "שליחה").click()

        doc = _wait_doc(db, tid, lambda d: d["comments"][-1].get("body") == "התשובה שלי", "התשובה במסד", tp, nid)
        stored_ids = [c["id"] for c in doc["comments"]]
        assert stored_ids[:2] == [mine, newer["comment_id"]]
        comments = tp.wait_comments(nid, lambda cs: [c["id"] for c in cs] == stored_ids, "השרשור כפי שבמסד")
        assert [c["text"] for c in comments] == ["שלי, מתוקנת", "ועוד אחת", "התשובה שלי"]
        _assert_clean(tp)


def test_text_moved_to_the_reply_box_while_a_reply_is_sent_survives_its_success(
        wired_mongo, admin_live_server, chromium_executable):
    """**רק מה שנשלח יורד מתיבת הכתיבה** (ממצא בסקירה של PR #3769). התיבה נעולה למשתמש בזמן שליחה, אבל לא
    לקוד: כאן תשובה באוויר, ובינתיים נשמרת עריכה של תגובה שנמחקה בלשונית אחרת — ``comment_not_found``,
    השרשור נטען מחדש, ומה שהוקלד בעריכה עובר לתיבה ולטיוטה (``_resumeCommentUi``). עד 4.12.2026 הצלחת
    התשובה רוקנה את התיבה ואת הטיוטה כולן, והטקסט של העריכה — שהועבר לשם כדי לא להיעלם — נעלם. עכשיו
    נשאר בדיוק מה שלא נשלח: בתיבה, ובטיוטה (סגירה ופתיחה של החלונית מחזירות אותו)."""
    db = wired_mongo.get_db()
    held = []

    def route(r):
        if urlsplit(r.request.url).hostname != "127.0.0.1":
            r.abort()
        elif r.request.method == "POST" and r.request.url.endswith("/comments"):
            held.append(r)                       # התשובה מחכה עד שהבדיקה משחררת אותה
        else:
            r.continue_()

    with threads_page(admin_live_server, chromium_executable, db, route=route) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=380, h=260)
        tid = _thread(db, nid, (USER, "תגובה שתימחק", 30), (CC, "תשובה של סוכן", 20))
        mine, _theirs = _comment_ids(db, tid)
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)
        tp.comment_action(nid, mine, "edit").click()
        tp.wait_comments(nid, lambda cs: cs[0]["editor"] is not None, "תיבת העריכה")
        tp.page.keyboard.press("Control+A")
        tp.page.keyboard.type("טיוטת עריכה")
        tp.panel_input(nid).fill("תשובה ראשונה")
        assert nt.delete_comment(db[nt.NOTE_THREADS_COLLECTION], user_id=USER_ID, note_id=nid, thread_id=tid,
                                 comment_id=mine)["removed"] is True
        tp.panel_button(nid, "שליחה").click()
        deadline = time.monotonic() + WAIT_S
        while not held and time.monotonic() < deadline:
            tp.page.wait_for_timeout(20)
        assert held, "התשובה לא נשלחה"

        tp.comment(nid, mine).get_by_role("button", name="שמירה", exact=True).click()
        poll(tp.page, f"""() => {{
            const box = document.querySelector('.sticky-note[data-note-id="{nid}"] .sticky-thread-composer textarea');
            return {{ok: !!box && box.value.includes('טיוטת עריכה'), value: box && box.value}};
        }}""", "טקסט העריכה הועבר לתיבה בזמן שהתשובה באוויר")
        assert tp.panel(nid)["input"]["value"] == "תשובה ראשונה\n\nטיוטת עריכה", "בקרה: התיבה קיבלה את הטקסט"
        held.pop().continue_()

        doc = _wait_doc(db, tid, lambda d: d["comments"][-1].get("body") == "תשובה ראשונה", "התשובה במסד", tp, nid)
        assert [c.get("body") for c in doc["comments"]] == ["תשובה של סוכן", "תשובה ראשונה"]
        tp.wait_comments(nid, lambda cs: [c["text"] for c in cs] == ["תשובה של סוכן", "תשובה ראשונה"],
                         "התשובה מוצגת")
        assert tp.panel(nid)["input"]["value"] == "טיוטת עריכה", "רק מה שנשלח ירד"

        tp.panel_button(nid, "סגירת השרשור").click()
        poll(tp.page, f"""() => ({{ok: !document.querySelector('.sticky-note[data-note-id="{nid}"] > '
                + '[data-testid="thread-panel"]')}})""", "החלונית נסגרה")
        tp.bubble(nid, tid).click()
        tp.wait_comments(nid, lambda cs: len(cs) == 2, "השרשור נפתח שוב")
        assert tp.panel(nid)["input"]["value"] == "טיוטת עריכה", "הטיוטה שמרה את מה שלא נשלח"
        _assert_clean(tp)


#: הגובה המינימלי המחושב של שתי התיבות בחלונית, מול מה **שהוצהר** בכלל של כל אחת (CSSOM, לפי הסלקטור).
#: ``null`` לכלל שלא נמצא — כך גם כלל שנמחק או ששמו השתנה נכשל כאן, ולא עובר בשקט.
BOX_HEIGHTS_JS = """(nid) => {
  const declared = (selector) => {
    for (const sheet of document.styleSheets) {
      let rules;
      try { rules = sheet.cssRules; } catch (e) { continue; }
      for (const rule of rules) {
        if (rule.selectorText === selector && rule.style.minHeight) return rule.style.minHeight;
      }
    }
    return null;
  };
  const p = document.querySelector(`.sticky-note[data-note-id="${nid}"] > [data-testid="thread-panel"]`);
  const editor = p && p.querySelector('.sticky-thread-edit-input');
  const composer = p && p.querySelector('.sticky-thread-composer .sticky-thread-input');
  const narrow = !!p && p.classList.contains('is-narrow');
  return {
    narrow,
    editor: editor ? getComputedStyle(editor).minHeight : null,
    editorDeclared: declared('.sticky-note .sticky-thread-edit-input'),
    composer: composer ? getComputedStyle(composer).minHeight : null,
    composerDeclared: declared(narrow
      ? '.sticky-note .sticky-thread-panel.is-narrow .sticky-thread-composer .sticky-thread-input'
      : '.sticky-note .sticky-thread-composer .sticky-thread-input'),
  };
}"""


@pytest.mark.parametrize("width,narrow", [(380, False), (260, True)], ids=["wide", "narrow"])
def test_each_box_gets_the_height_its_own_rule_declares(wired_mongo, admin_live_server, chromium_executable,
                                                        width, narrow):
    """**לכל תיבה מקום אחד שקובע את הגובה שלה** (H7, "שתי נוסחאות לאותו מימד"). תיבת העריכה נושאת גם את
    ``sticky-thread-input``, בשביל הרקע, הגבול והפוקוס של תיבת הכתיבה. עד 4.12.2026 הגבהים של תיבת הכתיבה
    (64, ו-56 בחלונית צרה) ישבו על המחלקה המשותפת, בספציפיות שווה או גבוהה מזו של תיבת העריכה ומאוחר יותר
    בקובץ — ולכן ה-96 שהוצהר לתיבת העריכה לא חל אף פעם: היא קיבלה 64 בחלונית רחבה ו-56 בצרה (נמדד כאן,
    על הקוד שלפני התיקון). עכשיו הגבהים של תיבת הכתיבה חלים רק עליה."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=420, y=240, w=width, h=260)
        tid = _thread(db, nid, (USER, "שלי", 30), (CC, "של סוכן", 20))
        mine, _theirs = _comment_ids(db, tid)
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)
        tp.comment_action(nid, mine, "edit").click()
        tp.wait_comments(nid, lambda cs: cs[0]["editor"] is not None, "תיבת העריכה")

        heights = tp.page.evaluate(BOX_HEIGHTS_JS, nid)

        assert heights["narrow"] is narrow, heights
        assert heights["editorDeclared"] and heights["composerDeclared"], heights
        assert heights["editor"] == heights["editorDeclared"], f"תיבת העריכה: {heights}"
        assert heights["composer"] == heights["composerDeclared"], f"תיבת הכתיבה: {heights}"
        assert heights["editor"] != heights["composer"], heights
        _assert_clean(tp)


# --- Markdown בתגובות ------------------------------------------------------------------
#
# גוף התגובה נבנה במנוע של הפתק, במצב קריאה בלבד (``StickyMdRender.render`` ב-``_buildThreadComments``).
# מה שהמנוע בונה מאיזה קלט נבדק ב-node, מול הפתק (``tests/sticky-notes-target.test.js``, "תגובה בשרשור");
# כאן — מה שרק דפדפן רואה: איך זה נראה בחלונית, בכל ערכה וברוחב צר, והחיתוך של תגובה ארוכה.

#: תגובה עם כל מה שסוכן כותב בתגובה — וגם מה שבדרך כלל לא (טבלה רחבה, בלוק קוד, אלרט), כי המנוע מציג
#: הכול כמו בפתק, וזה צריך להיות קריא ולא לשבור את החלונית.
MD_COMMENT = (
    "# כותרת ראשית\n## כותרת משנה\nטקסט רגיל עם **מודגש** ו-==מרקר== ו-`קוד בשורה` ו-[קישור](https://example.com)\n"
    "1. ראשון\n2. שני\n- תבליט\n  - מקונן\n> ציטוט של משהו\n---\n- [ ] משימה פתוחה\n- [x] משימה סגורה\n"
    "::: details פרטים נוספים\nתוכן בתוך הבלוק המתקפל\n:::\n"
    "| עמודה ראשונה | עמודה שנייה ארוכה מאוד | עמודה שלישית ארוכה עוד יותר |\n|---|---|---|\n| א | ב | ג |\n"
    "```python\nprint('a very long line of code that should not fit in the narrow panel at all')\n```\n"
    "::: note\nתוכן של אלרט\n:::\n<script>window.__injected = 1</script>"
)
#: אחד-עשר פריטי רשימה — כל שורה של המנוע היא ``display: flex``, ו-``-webkit-line-clamp`` לא היה חותך אותה.
MD_LIST_COMMENT = "\n".join(f"- פריט **מספר {i}** עם `קוד` וטקסט שממשיך עוד קצת" for i in range(1, 12))
#: תגובה קצרה עם בלוק מתקפל ארוך — נכנסת בגובה כשהבלוק סגור, וגולשת כשהוא נפתח.
MD_DETAILS_COMMENT = "קצר\n::: details עוד פרטים\n" + "\n".join(f"שורה {i} בתוך הבלוק" for i in range(1, 10)) + "\n:::"

#: הצבע של הקישור בפתק (``--note-link`` ב-``sticky-md-render.css``) — נבחר בעין, ובכוונה אינו נמדד מול סף.
NOTE_LINK = "rgb(119, 122, 188)"

#: המבנה שבגוף התגובה הראשונה בחלונית — מה שנבנה, ומה שאסור שייבנה בתצוגה לקריאה בלבד.
MD_SHAPE_JS = """(nid) => {
  const p = document.querySelector(`.sticky-note[data-note-id="${nid}"] > [data-testid="thread-panel"]`);
  const body = p.querySelector('.sticky-thread-comment-body');
  const link = body.querySelector('a.sticky-md-link');
  const has = (sel) => !!body.querySelector(sel);
  return {
    built: ['.sticky-md-h1', '.sticky-md-bold', 'mark.sticky-md-mark', 'code.sticky-md-code', '.sticky-md-li.is-ol',
            '.sticky-md-li.is-ul', '.sticky-md-quote', '.sticky-md-rule', 'details.sticky-md-details', '.sticky-md-table',
            '.sticky-md-code-block', '.admonition'].filter((s) => !has(s)),
    link: link ? [link.getAttribute('href'), link.getAttribute('target'), link.getAttribute('rel')] : null,
    boxes: [...body.querySelectorAll('input.sticky-task-box')].map((b) => b.disabled),
    offsets: p.querySelectorAll('[data-char-offset]').length,
    copy: p.querySelectorAll('.sticky-md-code-copy').length,
    script: p.querySelectorAll('script').length, injected: window.__injected === 1,
    scriptText: body.textContent.includes('<script>window.__injected = 1</script>'),
  };
}"""

#: רוחב: העמוד אינו נגלל לרוחב, הטבלה נגללת בתוך העטיפה שלה, ובלוק הקוד נשבר לשורות כמו בפתק.
MD_WIDTH_JS = """(nid) => {
  const p = document.querySelector(`.sticky-note[data-note-id="${nid}"] > [data-testid="thread-panel"]`);
  const body = p.querySelector('.sticky-thread-comment-body');
  const card = body.closest('.sticky-thread-comment').getBoundingClientRect();
  const wrap = body.querySelector('.sticky-md-table-wrap');
  const code = body.querySelector('.sticky-md-code-block');
  const inside = (el) => { const r = el.getBoundingClientRect(); return r.left >= card.left - 0.5 && r.right <= card.right + 0.5; };
  return {page: [document.documentElement.scrollWidth, document.documentElement.clientWidth],
          body: [body.scrollWidth, body.clientWidth], wrap: [wrap.scrollWidth, wrap.clientWidth, inside(wrap)],
          code: [code.scrollWidth, code.clientWidth, inside(code)]};
}"""

#: מלבן של אלמנט בגוף התגובה הראשונה, אחרי גלילה אליו בתוך החלונית, וצבע הטקסט שלו. ``hit`` — הנקודה
#: שבמרכזו היא האלמנט או צאצא שלו, כלומר הדגימה היא של האלמנט ולא של מה שמעליו.
MD_ELEMENT_JS = """([nid, sel]) => {
  const p = document.querySelector(`.sticky-note[data-note-id="${nid}"] > [data-testid="thread-panel"]`);
  const el = p.querySelector('.sticky-thread-comment-body').querySelector(sel);
  if (!el) return null;
  el.scrollIntoView({block: 'center'});
  const r = el.getBoundingClientRect();
  const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return {x: r.left, y: r.top, w: r.width, h: r.height, color: getComputedStyle(el).color,
          hit: !!at && (at === el || el.contains(at))};
}"""

#: מה שנמדד מול 4.5:1 בכל ערכה — טקסט התוכן. **מחוץ לרשימה, בכוונה:** הקישור (``NOTE_LINK``, צבע הפתק
#: שנבחר בעין), הכותרת של אלרט (צבע ליטרלי של ``markdown-enhanced.css``, אותו אלרט כמו בתצוגת המסמך),
#: ותווית השפה של בלוק קוד (תווית קטנה בדיו העמום, כמו בפתק).
MD_TEXT_SELECTORS = (
    ".sticky-task-line.is-text", ".sticky-md-h1", ".sticky-md-bold", ".sticky-md-mark", ".sticky-md-code",
    ".sticky-md-li-body", ".sticky-md-bullet", ".sticky-md-quote", ".sticky-task-text", ".sticky-md-details-summary",
    ".details-content", ".sticky-md-cell", ".sticky-md-pre",
)

#: ערכה מיובאת כהה, עם טוקני בלוק מתקפל משלה — אם החלונית הייתה יורשת אותם, הם היו נראים כאן.
DARK_IMPORTED = (
    "--bg-primary:#1e1e1e;--bg-secondary:#252526;--text-primary:#d4d4d4;--text-secondary:#a0a0a0;--primary:#569cd6;"
    "--details-bg:#1b2b34;--details-border:#2d3f4a;--summary-bg:#22333d;--summary-color:#e0e0e0;"
    "--summary-arrow-color:#99aabb;--details-hover:#253945"
)
MD_THEMES = (("classic", None), ("dark", None), ("rose-pine-dawn", None), ("high-contrast", None),
             ("imported-dark", DARK_IMPORTED))


def _rgb_of(css):
    nums = [float(x) for x in re.findall(r"[\d.]+", css)]
    alpha = nums[3] if len(nums) > 3 else 1.0
    return nums[:3], alpha


def _wcag(a, b):
    def lum(rgb):
        f = [c / 255 for c in rgb]
        f = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in f]
        return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2]
    x, y = lum(a), lum(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


def _shot(tp, box):
    """צילום של המלבן — הרקע שמתחת לטקסט נדגם בפיקסלים, ולא נקרא מ-``getComputedStyle``: רקע שקוף, גרדיאנט
    או משטח של אב לא היו נראים שם (``sticky-notes-details-colors``: ``transparent`` שנמדד על קוד שבור)."""
    from PIL import Image

    clip = {"x": box["x"], "y": box["y"], "width": max(box["w"], 1), "height": max(box["h"], 1)}
    return Image.open(io.BytesIO(tp.page.screenshot(clip=clip))).convert("RGB")


def _set_theme(tp, theme, variables):
    tp.page.evaluate(
        """([t, v]) => { const r = document.documentElement;
          r.setAttribute('data-theme', t === 'imported-dark' ? 'custom' : t);
          if (t === 'imported-dark') r.setAttribute('data-theme-type', 'custom'); else r.removeAttribute('data-theme-type');
          r.style.cssText = v || ''; }""", [theme, variables])
    tp.settle()


def test_an_address_and_an_english_line_in_a_comment_read_like_in_the_note(wired_mongo, admin_live_server, chromium_executable):
    """גוף התגובה נבנה במנוע של הפתק, ולכן אותם שני כללים חלים בו: כתובת משמאל לימין, ושורה באנגלית עם הפיסוק בסוף. המדידה
    והבקרה שלה: ``tests/test_sticky_url_link_browser.py``."""
    slash, long = "https://example.com/docs/", "https://example.com/" + "a-long-segment/" * 12 + "end"
    hebrew = "https://example.com/מדריך/כתיבה"
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=300, y=200, w=420, h=260)
        tid = _thread(db, nid, (CC, f"ראו {hebrew}\nראו {slash}\nהנה {long}\nIt is short.", 20))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 1)
        root = f'.sticky-note[data-note-id="{nid}"] .sticky-thread-comment-body'
        links = poll(tp.page, URL_STATE_JS, "התגובה רונדרה", [root, [hebrew, slash, long]])["links"]
        english = tp.page.evaluate("(root) => (" + SHOWN_ROWS_JS + ")([...document.querySelectorAll(root + ' .sticky-task-line')].pop())", root)
        _assert_clean(tp)

    shown = f"https://example.com/{shown_rtl('מדריך')}/{shown_rtl('כתיבה')}"
    assert "".join(row["text"] for row in links[hebrew]["rows"]) == shown, links[hebrew]
    assert "".join(row["text"] for row in links[slash]["rows"]) == slash, links[slash]
    assert_wrapped_from_the_left(links[long])
    assert [row["text"] for row in english] == ["It is short."], english


def test_a_hebrew_comment_in_code_reads_in_a_comment_like_in_the_note(wired_mongo, admin_live_server, chromium_executable):
    """הערה בעברית עם מילים באנגלית, בבלוק קוד בתוך תגובה, נקראת כמו פסקה עברית — גם כשסוכן שלח את התגובה עם CRLF, שנשמר
    ומוצג כמו שנשלח. המדידה והבקרה שלה: ``tests/test_sticky_code_hebrew_browser.py``."""
    from test_rtl_code_tokens_browser import MEASURE_JS

    body = "שורה ראשונה עם id בעברית"
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=300, y=200, w=420, h=260)
        tid = _thread(db, nid, (CC, f"```yaml\r\nrun: |\r\n  {body}\r\nkey: value\r\n```", 20))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 1)
        root = f'.sticky-note[data-note-id="{nid}"] .sticky-thread-comment-body'
        shown = tp.page.evaluate(MEASURE_JS, [root, [body], [body], ".sticky-md-pre"])
        _assert_clean(tp)

    assert shown["wrapped"] == [body] and shown["needles"][0]["hebrew"], shown


def test_markdown_in_a_comment_is_drawn_like_the_note(wired_mongo, admin_live_server, chromium_executable):
    """תגובה עם Markdown מוצגת עם Markdown — ולקריאה בלבד: בלי היסטים של עריכה, צ'קבוקס שאי אפשר לסמן, בלי
    כפתור העתקה, ו-``<script>`` כטקסט. קישור נפתח בלשונית חדשה, ולחיצה על שורה אינה נכנסת לעריכה של הפתק.
    ובחלונית צרה (280) העמוד אינו נגלל לרוחב: הטבלה נגללת בעטיפה שלה, ובלוק הקוד נשבר לשורות כמו בפתק."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=760, y=300, w=NARROW_BELOW - 1, h=260)
        tid = _thread(db, nid, (CC, MD_COMMENT, 20))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        panel = tp.wait_panel(nid, "open", 1)
        assert panel["narrow"], panel
        tp.note(nid).locator(".sticky-thread-more-text").click()       # התגובה ארוכה — נפתחת כולה
        tp.wait_panel(nid, "open", 1)

        shape = tp.page.evaluate(MD_SHAPE_JS, nid)
        assert shape["built"] == [], f"לא נבנו: {shape['built']}"
        assert shape["link"] == ["https://example.com", "_blank", "noopener noreferrer"], shape
        assert shape["boxes"] == [True, True], shape                    # מוצגים, ומושבתים
        assert (shape["offsets"], shape["copy"]) == (0, 0), shape
        assert (shape["script"], shape["injected"], shape["scriptText"]) == (0, False, True), shape

        width = tp.page.evaluate(MD_WIDTH_JS, nid)
        assert width["page"][0] <= width["page"][1], width
        assert width["body"][0] <= width["body"][1], width              # שום דבר אינו דוחף את הגוף
        assert width["wrap"][0] > width["wrap"][1] and width["wrap"][2], width
        assert width["code"][0] <= width["code"][1] and width["code"][2], width

        # לחיצה על שורה בתגובה: החלונית נשארת, והפתק אינו נכנס לעריכה.
        tp.note(nid).locator(".sticky-thread-comment-body .sticky-md-quote").click()
        assert tp.panel(nid)["open"]
        assert tp.page.evaluate("(nid) => document.activeElement === document.querySelector("
                                "`.sticky-note[data-note-id=\"${nid}\"] .sticky-note-content`)", nid) is False
        # קישור: לשונית חדשה, והעמוד נשאר במקומו. המארח החיצוני נקטע (``_local_only``), ולכן נבדקת הפתיחה.
        url = tp.page.url
        with tp.context.expect_page() as popup:
            tp.note(nid).locator(".sticky-thread-comment-body a.sticky-md-link").click()
        popup.value.close()
        assert tp.page.url == url and tp.panel(nid)["open"]
        _assert_clean(tp)


def test_a_long_markdown_comment_is_clamped_and_an_opened_block_inside_extends_it(
        wired_mongo, admin_live_server, chromium_executable):
    """תגובה ארוכה עם Markdown נחתכת לגובה של 6 שורות, עם "הצגת הכול" — גם כשהשורות שלה הן פריטי רשימה
    (``-webkit-line-clamp`` השאיר אותה בגובה המלא, בלי כפתור). ותגובה קצרה עם בלוק מתקפל: כשהבלוק נפתח והיא
    גולשת, "הצגת הכול" מופיע — בלעדיו ההמשך היה נבלע ב-``overflow: hidden`` — וכשהוא נסגר, הכפתור יורד."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=60, y=300, w=420, h=260)
        tid = _thread(db, nid, (CC, MD_LIST_COMMENT, 20), (USER, MD_DETAILS_COMMENT, 10))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)
        listed, short = tp.wait_more_text(nid, 0, f"הצגת הכול · {len(MD_LIST_COMMENT)} תווים")["comments"]
        assert listed["clamped"] and _near(listed["bodyHeight"], 6 * listed["lineHeight"], 1), listed
        assert listed["more"] == f"הצגת הכול · {len(MD_LIST_COMMENT)} תווים", listed
        assert short["clamped"] and short["more"] is None, short       # הבלוק סגור — נכנסת בגובה

        tp.note(nid).locator(".sticky-thread-comment").nth(1).locator("summary").click()
        poll(tp.page, "(nid) => { const c = document.querySelectorAll(`.sticky-note[data-note-id=\"${nid}\"] "
                      ".sticky-thread-comment`)[1]; const m = c.querySelector('.sticky-thread-more-text');"
                      " return {ok: !!m, text: m && m.textContent}; }", "הצגת הכול אחרי פתיחת הבלוק", nid)
        assert tp.panel(nid)["comments"][1]["more"] == f"הצגת הכול · {len(MD_DETAILS_COMMENT)} תווים"
        tp.note(nid).locator(".sticky-thread-comment").nth(1).locator("summary").click()
        poll(tp.page, "(nid) => !document.querySelectorAll(`.sticky-note[data-note-id=\"${nid}\"] "
                      ".sticky-thread-comment`)[1].querySelector('.sticky-thread-more-text')",
             "הכפתור יורד כשהבלוק נסגר", nid)

        tp.note(nid).get_by_role("button", name=listed["more"]).click()
        opened = tp.wait_more_text(nid, 0, "הצגת פחות")["comments"][0]
        assert not opened["clamped"] and opened["bodyHeight"] > 6 * opened["lineHeight"], opened
        assert opened["more"] == "הצגת פחות"
        _assert_clean(tp)


def test_markdown_in_a_comment_is_readable_in_every_theme(wired_mongo, admin_live_server, chromium_executable):
    """כל טקסט של התוכן עומד ב-4.5:1 מול הרקע שהוא יושב עליו, בכל ערכה — הרקע בדגימת פיקסל. **החלונית היא
    "נייר" בכל ערכה חוץ מניגודיות גבוהה, שבה היא שחורה**, ולכן הגוף של התגובה מספק ערך לטוקני הדיו שהתוכן קורא
    (``sticky-notes.css``). לפני התיקון, בניגודיות גבוהה: כותרת של בלוק מתקפל 2.02, ציטוט ותבליט 4.48, והקו
    המפריד נבלע בשחור (1.2); בערכות האחרות ציטוט ותבליט 4.05 על כרטיס התגובה. הקו המפריד הוא קישוט ולא טקסט,
    ולכן נדרש רק שייראה (1.5 ומעלה) — בערכות הבהירות הוא 1.7 על כרטיס התגובה, בגוון שהפתק נותן לו (נמדד כאן,
    19.11.2026)."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=60, y=300, w=420, h=260)
        tid = _thread(db, nid, (CC, MD_COMMENT, 20))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 1)
        tp.note(nid).locator(".sticky-thread-more-text").click()
        tp.wait_panel(nid, "open", 1)
        tp.note(nid).locator(".sticky-thread-comment-body summary").click()     # התוכן של הבלוק — גלוי
        measured, links, rules = [], [], []
        for theme, variables in MD_THEMES:
            _set_theme(tp, theme, variables)
            for sel in MD_TEXT_SELECTORS:
                box = tp.page.evaluate(MD_ELEMENT_JS, [nid, sel])
                assert box and box["hit"], (theme, sel, box)
                bg = Counter(_shot(tp, box).getdata()).most_common(1)[0][0]
                fg, alpha = _rgb_of(box["color"])
                fg = [f * alpha + b * (1 - alpha) for f, b in zip(fg, bg)]
                measured.append((theme, sel, round(_wcag(fg, bg), 2)))
            link = tp.page.evaluate(MD_ELEMENT_JS, [nid, "a.sticky-md-link"])
            links.append((theme, link["color"]))
            # הקו המפריד: השורה שלו (עם הריפוד), והפיקסל הרחוק ביותר מהרקע שלה.
            row = tp.page.evaluate(MD_ELEMENT_JS, [nid, ".sticky-md-hr"])
            pixels = Counter(_shot(tp, row).getdata())
            bg = pixels.most_common(1)[0][0]
            line = max(pixels, key=lambda px: _wcag(px, bg))
            rules.append((theme, round(_wcag(line, bg), 2)))
        _assert_clean(tp)
    low = [m for m in measured if m[2] < 4.5]
    assert low == [], f"טקסט מתחת ל-4.5:1: {low}"
    assert [t for t, _ in links] == [t for t, _ in MD_THEMES] and {c for _, c in links} == {NOTE_LINK}, links
    assert all(r >= 1.5 for _, r in rules), rules


# --- קדמת הערימה ----------------------------------------------------------------------


def test_a_new_note_opens_above_a_note_with_an_open_thread(wired_mongo, admin_live_server, chromium_executable):
    """פתיחת שרשור מעלה את הפתק שלו לקדמת הערימה (``_openThread``), ופתק שנוצר אחרי זה נפתח
    **מעליו**: הוא הפתק האחרון שנוצר. לפני התיקון ``createNote`` לא העלה את הפתק החדש — הוא נכנס
    אחרון ל-DOM, וזה מספיק רק מול פתקים שלא הועלו — ולכן נפתח מתחת לפתק שהשרשור שלו פתוח.

    "מעליו" נמדד במה שהדפדפן מוצא באמצע החפיפה (``top_note_in_overlap``), ולא ב-``z-index``.
    החלונית נשארת פתוחה בכוונה, כי זה התרחיש. היא ילד של A, ולכן כשהיא מה שמצויר באמצע החפיפה,
    ``top_note_in_overlap`` מחזיר את A — וזה בדיוק מה שנמדד לפני התיקון."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        # פתק חדש נולד במרחק קבוע מהפינה הנראית של הלוח (``_newNotePosition``). A יושב כך שהחדש,
        # בגודל של פתק חדש במסך רחב, יחפוף אותו — והבקרה שבתוך ``top_note_in_overlap`` מוודאת.
        a = _board_note(tp, board, x=300, y=260, w=420, h=260, content="פתק A")
        tid = _thread(db, a, (USER, "שאלה", 10), (CC, "תשובה", 5))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(a, 1)
        tp.bubble(a, tid).click()
        tp.wait_panel(a, "open", 2)
        tp.page.locator(".sticky-note-fab").click()
        b = poll(tp.page, """(a) => {
              const ids = [...document.querySelectorAll('.sticky-note')].map((n) => n.dataset.noteId);
              const fresh = ids.filter((id) => id !== a);
              return fresh.length === 1 ? {ok: true, id: fresh[0]} : {ok: false, ids};
            }""", "הפתק החדש נוצר", a)["id"]
        tp.settle()

        assert tp.panel(a)["open"], "בקרה: החלונית של A נסגרה, והתרחיש כבר אינו של שרשור פתוח"
        res = top_note_in_overlap(tp.page, a, b)
        assert res["top"] == b, f"הפתק החדש נפתח מתחת ל-A: {res}"
        _assert_clean(tp)


# --- קישור ישיר ושלושת המשטחים ------------------------------------------------------------


def test_a_link_to_a_thread_opens_it_once(wired_mongo, admin_live_server, chromium_executable):
    """``/note/<id>?thread=<id>`` (הקישור שבהתראה) פותח את השרשור — פעם אחת. שרשור של פתק אחר
    נענה בשרת ב-404, והחלונית אומרת שהוא לא קיים; ופרמטר פגום נזרק בקישור הקבוע."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=200, y=260, w=420, h=260)
        far = _board_note(tp, board, x=760, y=260, w=300, h=200)
        _thread(db, nid, (USER, "ראשון", 40))
        t2 = _thread(db, nid, (USER, "שני", 30), (CC, "תשובה", 20))
        foreign = _thread(db, far, (USER, "של פתק אחר", 30))

        tp.goto(f"/note/{nid}?thread={t2}")
        assert urlsplit(tp.page.url).path == f"/boards/{board}"
        panel = tp.wait_panel(nid, "open", 2)
        assert panel["title"] == "שרשור 2"
        tp.goto(f"/boards/{board}")                              # בלי הפרמטר — אין חלונית
        tp.wait_bubbles(nid, 2)
        time.sleep(0.5)
        assert tp.panel(nid) == {"open": False}

        tp.goto(f"/note/{nid}?thread={foreign}")
        panel = tp.wait_panel(nid, "error")
        assert panel["status"] == "השרשור הזה כבר לא קיים." and not panel["composer"]

        tp.goto(f"/note/{nid}?thread=../../x")
        assert "thread" not in tp.page.url
        tp.wait_bubbles(nid, 2)
        time.sleep(0.5)
        assert tp.panel(nid) == {"open": False}
        _assert_clean(tp)


def test_threads_that_did_not_load_are_retried_from_the_button(
        wired_mongo, admin_live_server, chromium_executable):
    """רשימת פתקים שחזרה בלי תקצירים (``threads_unavailable``) אינה "אין שרשורים": 💬 אומר
    שהם לא נטענו, ולחיצה עליו קוראת שוב. והקאש המקומי אינו שומר תקצירים בכלל."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=200, y=260, w=420, h=260)
        _thread(db, nid, (USER, "שאלה", 40), (CC, "תשובה", 30))

        def without_summaries(route):
            # התשובה האמיתית מהשרת, בלי מה שהשרת משמיט כשהשאילתה של השרשורים נכשלה: התקצירים וסימן השינוי שלהם
            # (``_with_thread_summaries``), וגם בדגימה, שהראוט הזה תופס גם היא (``?versions=1`` —
            # ``_note_versions_answer``). סימן שהיה נשאר בדגימה היה מביא את הבועות לבד לפני הלחיצה.
            response = route.fetch()
            data = response.json()
            for note in data.get("notes", []):
                note.pop("threads", None)
                note.pop("threads_revision", None)
            data["threads_unavailable"] = True
            # בלי ``content-length`` המקורי: הגוף החדש באורך אחר, ואורך ישן היה חותך אותו.
            headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
            route.fulfill(status=response.status, headers=headers, body=json.dumps(data))

        # ביטוי רגולרי ולא glob: רשימת הפתקים נטענת עם ``?_=<זמן>``, ובכתובת יש ``?``.
        tp.page.route(re.compile(rf"/api/sticky-notes/board/{board}(\?|$)"), without_summaries)
        tp.goto(f"/boards/{board}")
        threads_btn = tp.note(nid).locator(".sticky-note-threads-btn")
        poll(tp.page, "(nid) => document.querySelector(`.sticky-note[data-note-id=\"${nid}\"]"
                      " .sticky-note-threads-btn`)?.classList.contains('is-unavailable')", "💬 מסומן 'לא נטענו'", nid)
        assert threads_btn.get_attribute("title") == "השרשורים לא נטענו — לחיצה תנסה שוב"
        assert tp.bubbles(nid)["slots"] == []
        threads_btn.click()
        assert tp.wait_bubbles(nid, 1)["slots"][0]["text"] == "2"
        assert "is-unavailable" not in threads_btn.get_attribute("class")
        assert threads_btn.get_attribute("title") == "שרשור חדש"
        assert tp.panel(nid) == {"open": False}                  # הניסיון החוזר אינו פותח שרשור חדש

        cached = tp.page.evaluate("(key) => localStorage.getItem(key)", f"sticky-notes:board:{board}")
        assert cached and '"threads"' not in cached, cached
        _assert_clean(tp)


def test_a_narrow_screen_shrinks_the_panel_before_moving_it(wired_mongo, admin_live_server, chromium_executable):
    """H7: כשהמסך צר מהחלונית ומהשוליים, החלונית מתכווצת קודם — ורק אז זזה אל תוך המסך."""
    db = wired_mongo.get_db()
    screen = {"width": 300, "height": 700}
    with threads_page(admin_live_server, chromium_executable, db, viewport=screen) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=10, y=200, w=260, h=200)
        tid = _thread(db, nid, (USER, "שאלה", 40))
        tp.goto(f"/boards/{board}")
        tp.wait_bubbles(nid, 1)
        tp.bubble(nid, tid).click()
        panel = tp.wait_panel(nid, "open", 1)
        room = screen["width"] - 2 * SCREEN_GAP
        assert room < PANEL_NARROW_W
        assert _near(panel["rect"]["width"], room, 1), panel["rect"]
        assert panel["rect"]["left"] >= SCREEN_GAP - 1 and panel["rect"]["right"] <= screen["width"] - SCREEN_GAP + 1
        bubble = tp.bubbles(nid)["slots"][0]
        assert panel["rect"]["left"] + 10 <= _center_x(panel["arrow"]) <= panel["rect"]["right"] - 10
        assert _near(_center_x(panel["arrow"]), _center_x(bubble["rect"]), 1)
        _assert_clean(tp)


def _md_file(db, name="threads.md"):
    oid = ObjectId()
    db.code_snippets.insert_one({
        "_id": oid, "user_id": USER_ID, "file_name": name, "code": "# כותרת\n\nפסקה ראשונה.\n",
        "programming_language": "markdown", "version": 1, "is_active": True,
    })
    return str(oid)


def test_markdown_file_surface(wired_mongo, admin_live_server, chromium_executable):
    """תצוגת Markdown של קובץ: אותן בועות, ותשובה שנשמרת — וגם הקישור הישיר לשרשור."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        fid = _md_file(db)
        nid = tp.api("POST", f"/api/sticky-notes/{fid}",
                     {"content": "פתק על קובץ", "position": {"x": 300, "y": 260},
                      "size": {"width": 260, "height": 200}})["id"]
        tid = _thread(db, nid, (USER, "שאלה על הקובץ", 40), (CC, "תשובה", 30))
        tp.goto(f"/md/{fid}")
        row = tp.wait_bubbles(nid, 1)
        bubble = row["slots"][0]
        assert (bubble["text"], bubble["bg"]) == ("2", TONES[0]) and bubble["waiting"] is not None
        assert _near(bubble["rect"]["width"], PILL_W) and _near(bubble["rect"]["right"], row["pad"]["right"] - EDGE)
        assert _near((bubble["anchor"]["top"] + bubble["anchor"]["bottom"]) / 2, row["pad"]["top"])
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)
        tp.panel_input(nid).fill("תשובה מה-Markdown")
        tp.panel_button(nid, "שליחה").click()
        tp.wait_panel(nid, "open", 3)
        assert _bodies(_wait_doc(db, tid, lambda d: d["comment_count"] == 3, "נשמר"))[-1] == "תשובה מה-Markdown"

        tp.goto(f"/note/{nid}?thread={tid}")
        assert urlsplit(tp.page.url).path == f"/md/{fid}"
        assert tp.wait_panel(nid, "open", 3)["title"] == "שרשור 1"
        _assert_clean(tp)


REPO = "CodeBot"
REPO_PATH = "docs/threads.md"


def _repo_api(route):
    """ה-API של דפדפן הריפו מזויף, כמו ב-``tests/test_repo_notes_browser.py`` — וכל השאר, כולל
    הפתקים והשרשורים, עובר לשרת האמיתי."""
    url = urlsplit(route.request.url)
    if url.hostname != "127.0.0.1":
        route.abort()
        return
    path = unquote(url.path)
    body = None
    if path == f"/repo/api/file/{REPO_PATH}":
        body = {"content": "# מסמך\n\n" + "\n".join(f"שורה {i}" for i in range(40)),
                "language": "markdown", "path": REPO_PATH}
    elif path == "/repo/api/tree":
        body = [{"name": REPO_PATH.rsplit("/", 1)[-1], "path": REPO_PATH, "type": "file"}]
    elif path == "/repo/api/repos":
        body = {"success": True, "repos": [{"repo_name": REPO}], "current": REPO, "current_source": "default"}
    elif path.startswith("/repo/api/"):
        body = {"success": True, "types": []}
    if body is None:
        route.continue_()
    else:
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


def test_repo_browser_surface(wired_mongo, admin_live_server, chromium_executable):
    """דפדפן הריפו: אותן בועות ותשובה שנשמרת. והקישור הישיר מהתראה פותח את השרשור ויורד
    מהכתובת יחד עם ``repo`` ו-``note`` (``consumeOneShotUrlParams``), כשה-hash נשאר."""
    db = wired_mongo.get_db()
    # הריפו ממורר והקובץ בעץ — מה שיצירת פתק ריפו דורשת (``mirrored_repo_names``,
    # ``repo_file_exists``).
    db.repo_metadata.insert_one({"repo_name": REPO})
    db.repo_files.insert_one({"repo_name": REPO, "path": REPO_PATH})
    with threads_page(admin_live_server, chromium_executable, db, route=_repo_api,
                      local_storage={f"repo-notes:{REPO}:{REPO_PATH}": "1"}) as tp:
        nid = tp.api("POST", f"/api/sticky-notes/repo/{REPO}/{REPO_PATH}",
                     {"content": "פתק על קובץ בריפו", "position": {"x": 300, "y": 200},
                      "size": {"width": 260, "height": 200}})["id"]
        tid = _thread(db, nid, (USER, "שאלה על הריפו", 40), (CC, "תשובה", 30))
        tp.goto(f"/repo/#file={REPO_PATH}")
        poll(tp.page, "() => !!(window.repoNotes && window.repoNotes.hasManager())", "מנהל הפתקים הורכב")
        row = tp.wait_bubbles(nid, 1)
        bubble = row["slots"][0]
        assert (bubble["text"], bubble["bg"]) == ("2", TONES[0]) and _near(bubble["rect"]["height"], PILL_H)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)
        tp.panel_input(nid).fill("תשובה מדפדפן הריפו")
        tp.panel_button(nid, "שליחה").click()
        tp.wait_panel(nid, "open", 3)
        assert _bodies(_wait_doc(db, tid, lambda d: d["comment_count"] == 3, "נשמר"))[-1] == "תשובה מדפדפן הריפו"

        tp.goto(f"/note/{nid}?thread={tid}")
        assert tp.wait_panel(nid, "open", 3)["title"] == "שרשור 1"
        url = urlsplit(tp.page.url)
        assert url.path == "/repo/" and url.query == "", tp.page.url
        assert unquote(url.fragment) == f"file={REPO_PATH}"
        _assert_clean(tp)


# --- "עצר ומחכה לך" ----------------------------------------------------------------------------
#
# הפתק "עצר ומחכה לך בשרשורים" ב-Ck, ו"עצר ומחכה לך" (``.fx-knock``) במילון התנועה: סוכן מסמן תגובה שהעבודה שלו
# נעצרה עליה (``blocks_on_user``), והיא דופקת בעדינות עד שעונים. הערכים — מהפתק: שתי נקישות כל 6 שניות, הבועה עולה
# 2px, הנקודה גדלה פי 1.35 וטבעת דוהה ממנה עד 9px; כל הדפיקות במסך בשעון אחד; קפיצת כניסה (``bellPop``) פעם אחת,
# רק כשתגובה מסומנת מגיעה בעמוד פתוח. **הדפיקה היא אנימציה אינסופית**, ולכן ``ThreadsPage.settle`` — שממתין שאף
# אנימציה לא תרוץ — אינו שמיש כאן: ``_knock_settle`` ממתין לכל השאר.

KNOCK_PERIOD_MS = 6000
#: אנימציות שרצות כל הזמן כשיש שרשור שמחכה — הדפיקות. כל אנימציה אחרת (כניסה, קפיצה) נגמרת.
KNOCK_SETTLED_JS = f"""() => !document.getAnimations().some((a) => {STILL_GOING_JS}(a)
    && !String(a.animationName || '').startsWith('sticky-knock'))"""

#: כל מה שדופק בעמוד, עם השלב שלו בשעון: הזמן המקומי של האנימציה, פחות ההשהיה, ``mod`` המחזור. ``alignKnocks`` מציב
#: לכל דפיקה ``startTime = 0`` — תחילת ציר הזמן של המסמך — ולכן דפיקות בשעון אחד הן דפיקות עם אותו שלב.
KNOCKS_JS = """() => document.getAnimations()
  .filter(a => String(a.animationName || '').startsWith('sticky-knock'))
  .map(a => { const t = a.effect.getComputedTiming(); const el = a.effect.target;
    return {name: a.animationName, cls: el.className, state: a.playState, phase: (t.localTime - t.delay) % t.duration,
            localTime: t.localTime, delay: t.delay, duration: t.duration, iterations: t.iterations,
            thread: (el.closest('[data-thread-id]')
              || el.closest('.sticky-thread-slot')?.querySelector('[data-thread-id]'))
              ?.getAttribute('data-thread-id') || null}; })"""

#: מצב הדפיקה של הבועות של פתק: לכל תא — האם הוא דופק, איזו אנימציה רצה על הבועה ועל הנקודה, והשם הנגיש.
KNOCK_ROW_JS = """(nid) => {
  const note = document.querySelector(`.sticky-note[data-note-id="${nid}"]`);
  const row = note && note.querySelector(':scope > .sticky-threads');
  if (!row) return null;
  return [...row.children].map(slot => {
    const b = slot.querySelector('.sticky-thread-bubble'); const dot = b.querySelector('.sticky-thread-waiting');
    return {id: b.getAttribute('data-thread-id'), knocking: slot.classList.contains('is-knocking'),
            active: b.classList.contains('is-active'), label: b.getAttribute('aria-label'),
            bubbleAnim: getComputedStyle(b).animationName, dotAnim: dot ? getComputedStyle(dot).animationName : null};
  });
}"""

#: התווית "עצר ומחכה לך" בחלונית — על איזו תגובה, מה כתוב בה, מה זז, וצבע הטקסט.
KNOCK_LABEL_JS = """(nid) => {
  const p = document.querySelector(`.sticky-note[data-note-id="${nid}"] > [data-testid="thread-panel"]`);
  if (!p) return null;
  return [...p.querySelectorAll('[data-testid="thread-blocked-label"]')].map(tag => {
    const card = tag.closest('.sticky-thread-comment'); const dot = tag.querySelector('.sticky-thread-blocked-dot');
    const text = tag.querySelector('.sticky-thread-blocked-text');
    return {comment: card.getAttribute('data-comment-id'), text: text.textContent,
            dotAnim: getComputedStyle(dot).animationName, tagAnim: getComputedStyle(tag).animationName,
            cardAnim: getComputedStyle(card).animationName, color: getComputedStyle(text).color,
            dotBg: getComputedStyle(dot).backgroundColor, afterAuthor: tag.previousElementSibling
              && tag.previousElementSibling.classList.contains('sticky-thread-author')};
  });
}"""

#: סופר את הקפיצות של "עצר ומחכה לך" — ``AnimUtils.play`` עם התזמון ``MOTION.knockPop`` — מרגע ההתקנה.
COUNT_POPS_JS = """() => {
  const A = window.AnimUtils;
  if (!A.__popsCounted) {
    const play = A.play;
    window.__knockPops = [];
    A.play = function (nodes, keyframes, timing) {
      if (timing === A.MOTION.knockPop) for (const n of nodes) window.__knockPops.push(n.className);
      return play.apply(this, arguments);
    };
    A.__popsCounted = true;
  }
  window.__knockPops.length = 0;
}"""


def _blocked_thread(db, note_id, *comments):
    """שרשור שהתגובה האחרונה בו של סוכן שסימן אותה "עצר ומחכה לך" — כמו ש-``codekeeper_comment_note`` כותב.
    ``comments`` — ``(כותב, גוף, לפני כמה דקות)`` שקודמים לה; התגובה המסומנת אחרונה, לפני דקה."""
    coll = db[nt.NOTE_THREADS_COLLECTION]
    now = datetime.now(timezone.utc)
    if comments:
        tid = _thread(db, note_id, *comments)
        res = nt.add_comment(coll, user_id=USER_ID, note_id=note_id, thread_id=tid, author=CC,
                             body="לפני שאמשיך: למחוק את הטבלה הישנה, או להשאיר גיבוי?", blocks_on_user=True,
                             now=now - timedelta(minutes=1))
    else:
        res = nt.create_thread(coll, user_id=USER_ID, note_id=note_id, author=CC, blocks_on_user=True,
                               body="לפני שאמשיך: למחוק את הטבלה הישנה, או להשאיר גיבוי?",
                               now=now - timedelta(minutes=1))
        tid = res["thread_id"]
    assert res["ok"], res
    return tid


def _matrix(css):
    """``transform`` מחושב כרשימת המספרים של ``matrix(a, b, c, d, e, f)`` — ``none`` היא מטריצת היחידה."""
    if css == "none":
        return [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    return [float(x) for x in re.findall(r"-?[\d.]+(?:e-?\d+)?", css)]


def _same_matrix(css, expected):
    return all(abs(a - b) < 1e-6 for a, b in zip(_matrix(css), expected)) and len(_matrix(css)) == 6


def _knock_settle(tp):
    poll(tp.page, KNOCK_SETTLED_JS, "אין אנימציה שרצה חוץ מהדפיקות")


def _knock_row(tp, nid, count):
    """שורת הבועות של הפתק, כשיש בה ``count`` תאים ושום אנימציה חוץ מהדפיקות אינה רצה."""
    poll(tp.page, "([nid, n]) => { const r = document.querySelector(`.sticky-note[data-note-id=\"${nid}\"]"
                  " > .sticky-threads`); return {ok: !!r && r.children.length === n}; }",
         f"{count} בועות מעל הפתק", [nid, count])
    _knock_settle(tp)
    return tp.page.evaluate(KNOCK_ROW_JS, nid)


def _poll_board(tp):
    """סבב דגימה של הלוח עכשיו (``_livePoll.pollNow``), בלי לחכות 15 שניות."""
    tp.page.evaluate("() => window._boardNotes._livePoll.pollNow()")


def _transform_at(tp, selector, fraction):
    """מה שהאנימציה של האלמנט מציירת ב-``fraction`` מהמחזור — ``transform`` ו-``box-shadow``. מזיזים את הזמן שלה לשם,
    קוראים, ומחזירים אותה לשעון המשותף (``startTime = 0``, כמו ש-``alignKnocks`` מציב)."""
    return tp.page.evaluate("""([sel, f]) => {
      const el = document.querySelector(sel); const a = el.getAnimations()[0];
      a.currentTime = f * a.effect.getComputedTiming().duration;
      const cs = getComputedStyle(el); const out = {transform: cs.transform, shadow: cs.boxShadow};
      a.startTime = 0; return out; }""", [selector, fraction])


def test_a_blocked_thread_knocks_on_its_bubble_and_on_its_comment_when_open(
        wired_mongo, admin_live_server, chromium_executable):
    """החלונית סגורה — הבועה של השרשור שעצר דופקת, ואיתה הנקודה, והשם הנגיש אומר "עצר ומחכה לך". שרשור שרק "מחכה
    לך" — נקודה אדומה בלי דפיקה. החלונית פתוחה — הבועה, שעכשיו פעילה, שותקת, והדפיקה עוברת לתווית ליד שם הכותב של
    התגובה האחרונה; הכרטיס של התגובה אינו זז. נסגרת — הבועה חוזרת לדפוק. והתנועה עצמה — לפי הפתק."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=300, y=240, w=300)
        blocked = _blocked_thread(db, nid, (USER, "אפשר להתחיל במיגרציה?", 10))
        waiting = _thread(db, nid, (USER, "מה המצב?", 9), (CC, "עובד על זה.", 8))
        quiet = _thread(db, nid, (USER, "רק לידיעה.", 7))
        tp.goto(f"/boards/{board}")
        row = {s["id"]: s for s in _knock_row(tp, nid, 3)}

        assert row[blocked]["knocking"] and not row[blocked]["active"]
        assert (row[blocked]["bubbleAnim"], row[blocked]["dotAnim"]) == ("sticky-knock-bubble", "sticky-knock-dot")
        assert row[blocked]["label"] == "שרשור 1 · 2 תגובות · עצר ומחכה לך"
        assert not row[waiting]["knocking"], row
        assert (row[waiting]["bubbleAnim"], row[waiting]["dotAnim"]) == ("none", "none"), row
        assert row[waiting]["label"] == "שרשור 2 · 2 תגובות · מחכה לך"
        assert not row[quiet]["knocking"] and row[quiet]["dotAnim"] is None

        # התנועה — מהפתק: מחזור של 6 שניות, אינסופי; ב-1.5% מהמחזור הבועה 2px למעלה והנקודה פי 1.35; ב-12% הטבעת 9px.
        knocks = tp.page.evaluate(KNOCKS_JS)
        assert {(k["name"], k["duration"], k["iterations"]) for k in knocks} == {
            ("sticky-knock-bubble", KNOCK_PERIOD_MS, float("inf")),
            ("sticky-knock-dot", KNOCK_PERIOD_MS, float("inf"))}, knocks
        slot = f'.sticky-note[data-note-id="{nid}"] .sticky-thread-slot.is-knocking'
        assert _same_matrix(_transform_at(tp, f"{slot} .sticky-thread-bubble", 0.015)["transform"], [1, 0, 0, 1, 0, -2])
        # ב-3% הבועה חוזרת למקומה — ``none`` של הפריים מתורגם במעבר למטריצת היחידה (עם שארית של נקודה צפה).
        assert _same_matrix(_transform_at(tp, f"{slot} .sticky-thread-bubble", 0.03)["transform"], [1, 0, 0, 1, 0, 0])
        assert _same_matrix(_transform_at(tp, f"{slot} .sticky-thread-waiting", 0.015)["transform"],
                            [1.35, 0, 0, 1.35, 0, 0])
        # ב-12% הטבעת ברדיוס 9px ושקופה לגמרי. כרומיום מסדר צבע שקוף לגמרי אחרי מעבר כ-``rgba(0, 0, 0, 0)``.
        faded = _transform_at(tp, f"{slot} .sticky-thread-waiting", 0.12)["shadow"]
        assert faded.endswith(", 0) 0px 0px 0px 9px"), faded

        tp.bubble(nid, blocked).click()
        tp.page.wait_for_selector('[data-testid="thread-blocked-label"]')
        _knock_settle(tp)
        row = {s["id"]: s for s in tp.page.evaluate(KNOCK_ROW_JS, nid)}
        assert row[blocked]["active"] and not row[blocked]["knocking"]
        assert (row[blocked]["bubbleAnim"], row[blocked]["dotAnim"]) == ("none", "none")
        doc = _doc(db, blocked)
        [label] = tp.page.evaluate(KNOCK_LABEL_JS, nid)
        assert label["comment"] == doc["comments"][-1]["id"] and doc["comments"][-1][nt.BLOCKS_ON_USER_FIELD] is True
        assert label["text"] == "עצר ומחכה לך" and label["afterAuthor"]
        assert (label["dotAnim"], label["tagAnim"], label["cardAnim"]) == ("sticky-knock-dot", "none", "none")
        assert label["dotBg"] == WAITING_RED and label["color"] != WAITING_RED, label

        tp.panel_button(nid, "סגירת השרשור").click()
        row = {s["id"]: s for s in _knock_row(tp, nid, 3)}
        assert row[blocked]["knocking"] and row[blocked]["bubbleAnim"] == "sticky-knock-bubble"
        _assert_clean(tp)


def test_knocks_on_one_screen_are_one_knock_also_after_a_rerender(
        wired_mongo, admin_live_server, chromium_executable):
    """"קול אחד בכל מסך": כמה שרשורים שמחכים — בפתקים שונים, וגם בועה שנבנתה מחדש אחרי זמן — דופקים באותו שלב של
    השעון. כל רינדור בונה את הבועות מאפס, ואנימציה על אלמנט חדש מתחילה מההתחלה; בלי ההיסט מהשעון המשותף, בועה שנבנתה
    מחדש הייתה דופקת לבד. **בלי סטייה:** כל אנימציית דפיקה מקובעת לראשית השעון של המסמך (``alignKnocks``). השהיה
    שלילית שמחושבת בבנייה — הצורה הקודמת של המימוש — נמדדה כאן בהפרש של 66ms, כי האנימציה מתחילה רק בעדכון הסגנון
    שאחרי הבנייה."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        first = _board_note(tp, board, x=200, y=240, w=280)
        second = _board_note(tp, board, x=640, y=300, w=280)
        _blocked_thread(db, first)
        _blocked_thread(db, second)
        other = _thread(db, second, (USER, "שרשור נוסף", 5))
        tp.goto(f"/boards/{board}")
        _knock_row(tp, first, 1)
        _knock_row(tp, second, 2)
        # רינדור של השורה של הפתק השני, שנייה וקצת אחרי הראשון: פתיחה וסגירה של שרשור אחר בו בונות אותה מחדש.
        tp.page.wait_for_timeout(1300)
        tp.bubble(second, other).click()
        # ``wait_panel`` ממתין שאף אנימציה לא תרוץ — והדפיקות רצות תמיד; לכן ממתינים לחלונית ישירות.
        tp.page.wait_for_selector(
            f'.sticky-note[data-note-id="{second}"] > [data-testid="thread-panel"][data-state="open"]')
        tp.panel_button(second, "סגירת השרשור").click()
        _knock_row(tp, second, 2)
        knocks = tp.page.evaluate(KNOCKS_JS)
        assert len(knocks) == 4, knocks       # בועה ונקודה בכל אחד משני הפתקים
        phases = sorted(k["phase"] for k in knocks)
        assert phases[-1] - phases[0] <= 1, knocks
        _assert_clean(tp)


def test_hidden_behind_plus_n_the_chip_and_its_row_knock_and_at_the_top_edge_it_still_knocks(
        wired_mongo, admin_live_server, chromium_executable):
    """השרשור שעצר מוסתר ב-"+N": "+N" דופק, והשם הנגיש שלו אומר "עצר ומחכה לך"; ברשימה הפתוחה שלו דופקת הנקודה
    שבשורה של אותו שרשור. ופתק בקצה העליון — שהבועות שלו עוברות לתחתית (``is-threads-below``) — דופק באותו אופן."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        # ארבעה תאים — ``floor((210 − 2·10) / 44)`` (``--thread-row-inset``, ``--thread-slot``): שלוש בועות ו-"+N".
        nid = _board_note(tp, board, x=400, y=260, w=210)
        threads = [_thread(db, nid, (USER, f"שרשור {k + 1}", 30 - k)) for k in range(4)]
        hidden = _blocked_thread(db, nid)                            # החמישי — מאחורי "+N"
        top = _board_note(tp, board, x=800, y=1, w=300)
        top_thread = _blocked_thread(db, top)
        tp.goto(f"/boards/{board}")
        row = _knock_row(tp, nid, 4)
        assert [s["id"] for s in row] == [*threads[:3], "more"]
        chip = row[-1]
        assert chip["knocking"], chip
        assert (chip["bubbleAnim"], chip["dotAnim"]) == ("sticky-knock-bubble", "sticky-knock-dot"), chip
        assert chip["label"].endswith("· עצר ומחכה לך"), chip
        assert not any(s["knocking"] for s in row[:3])

        tp.bubble(nid, "more").click()
        tp.page.wait_for_selector(".sticky-thread-menu")
        menu = tp.page.evaluate("""(tid) => {
          const item = document.querySelector(`.sticky-thread-menu [data-thread-id="${tid}"]`);
          const dot = item.querySelector('.sticky-thread-menu-waiting');
          return {anim: getComputedStyle(dot).animationName, label: item.getAttribute('aria-label')}; }""", hidden)
        assert menu == {"anim": "sticky-knock-dot", "label": "שרשור 5 · 1 תגובה · עצר ומחכה לך"}, menu

        poll(tp.page, "(nid) => document.querySelector(`.sticky-note[data-note-id=\"${nid}\"]`)"
                      "?.classList.contains('is-threads-below')", "הבועות של הפתק שבקצה עברו למטה", top)
        [at_top] = _knock_row(tp, top, 1)
        assert at_top["id"] == top_thread and at_top["knocking"] and at_top["bubbleAnim"] == "sticky-knock-bubble"
        _assert_clean(tp)


def test_a_marked_comment_that_arrives_knocks_without_reload_and_an_answer_elsewhere_stops_it(
        wired_mongo, admin_live_server, chromium_executable):
    """בלי רענון: תגובה מסומנת שסוכן כותב כשהלוח פתוח מגיעה בדגימה (תגובה אינה מזיזה את ``updated_at`` של הפתק —
    הדגימה נושאת את סימן השינוי של השרשורים), והבועה מתחילה לדפוק — עם קפיצה אחת של הנקודה, ולא עוד אחת ברינדור חוזר.
    תשובה של המשתמש ממכשיר אחר עוצרת את הדפיקה בדגימה הבאה, ומאותו מנגנון גם "מחכה לך" הרגיל מגיע ונעלם בלי רענון.
    ובטעינה מחדש — דופק, בלי קפיצה."""
    db = wired_mongo.get_db()
    coll = db[nt.NOTE_THREADS_COLLECTION]
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=300, y=240, w=300)
        tid = _thread(db, nid, (USER, "אפשר להתחיל?", 10))
        tp.goto(f"/boards/{board}")
        [slot] = _knock_row(tp, nid, 1)
        assert not slot["knocking"] and slot["dotAnim"] is None
        tp.page.evaluate(COUNT_POPS_JS)

        # סוכן עונה בלי סימון — "מחכה לך" מגיע בלי רענון, בלי דפיקה ובלי קפיצה.
        assert nt.add_comment(coll, user_id=USER_ID, note_id=nid, thread_id=tid, author=CC, body="בודק.")["ok"]
        _poll_board(tp)
        poll(tp.page, "(nid) => !!document.querySelector("
                      "`.sticky-note[data-note-id=\"${nid}\"] .sticky-thread-waiting`)",
             '"מחכה לך" הגיע בלי רענון', nid)
        [slot] = _knock_row(tp, nid, 1)
        assert not slot["knocking"] and tp.page.evaluate("() => window.__knockPops") == []

        # ועכשיו הוא עוצר ומחכה.
        assert nt.add_comment(coll, user_id=USER_ID, note_id=nid, thread_id=tid, author=CC,
                              body="עצרתי: איזו טבלה להעביר קודם?", blocks_on_user=True)["ok"]
        _poll_board(tp)
        poll(tp.page, "(nid) => !!document.querySelector(`.sticky-note[data-note-id=\"${nid}\"] .is-knocking`)",
             "הדפיקה התחילה בלי רענון", nid)
        [slot] = _knock_row(tp, nid, 1)
        assert slot["knocking"] and slot["label"].endswith("עצר ומחכה לך")
        assert tp.page.evaluate("() => window.__knockPops") == ["sticky-thread-waiting is-knocking"]
        # רינדור חוזר — שינוי רוחב החלון בונה את השורה מחדש — אינו קופץ שוב.
        tp.page.set_viewport_size({"width": 1180, "height": 800})
        _knock_row(tp, nid, 1)
        assert len(tp.page.evaluate("() => window.__knockPops")) == 1

        # המשתמש עונה ממכשיר אחר (ישירות למסד, כמו ראוט התשובה) — הדפיקה נעצרת בדגימה, בלי רענון.
        answer = nt.add_comment(coll, user_id=USER_ID, note_id=nid, thread_id=tid, author=USER, body="קודם את users.")
        assert answer["ok"], answer
        _poll_board(tp)
        poll(tp.page, "(nid) => !document.querySelector(`.sticky-note[data-note-id=\"${nid}\"] .is-knocking`)"
                      " && !document.querySelector(`.sticky-note[data-note-id=\"${nid}\"] .sticky-thread-waiting`)",
             "הדפיקה ו'מחכה לך' ירדו בלי רענון", nid)

        # הסוכן עוצר שוב, והעמוד נטען מחדש: דופק, ובלי קפיצה — הטעינה אינה "הגעה".
        assert nt.add_comment(coll, user_id=USER_ID, note_id=nid, thread_id=tid, author=CC,
                              body="ועכשיו orders?", blocks_on_user=True)["ok"]
        tp.goto(f"/boards/{board}")
        tp.page.evaluate(COUNT_POPS_JS)
        [slot] = _knock_row(tp, nid, 1)
        assert slot["knocking"]
        tp.page.wait_for_timeout(300)
        assert tp.page.evaluate("() => window.__knockPops") == []
        _assert_clean(tp)


def test_with_the_panel_open_a_marked_comment_shows_with_its_label_and_the_reply_text_stays(
        wired_mongo, admin_live_server, chromium_executable):
    """החלונית פתוחה על השרשור כשתגובה מסומנת מגיעה: החלונית נטענת שוב בשקט — בלי "טוען" — והתגובה מופיעה עם התווית
    "עצר ומחכה לך", שקופצת פעם אחת. מה שהוקלד בתיבת התשובה נשאר בה, והפוקוס לא זז."""
    db = wired_mongo.get_db()
    coll = db[nt.NOTE_THREADS_COLLECTION]
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=300, y=240, w=300)
        tid = _thread(db, nid, (USER, "אפשר להתחיל?", 10), (CC, "כן, מתחיל.", 9))
        tp.goto(f"/boards/{board}")
        _knock_row(tp, nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)
        tp.panel_input(nid).click()
        tp.page.keyboard.type("טיוטה באמצע")
        tp.page.evaluate(COUNT_POPS_JS)
        states = tp.page.evaluate("""(nid) => { window.__panelStates = [];
          const p = document.querySelector(`.sticky-note[data-note-id="${nid}"] > [data-testid="thread-panel"]`);
          new MutationObserver(() => window.__panelStates.push(p.dataset.state)).observe(p, {attributes: true,
            attributeFilter: ['data-state']}); return p.dataset.state; }""", nid)
        assert states == "open"

        assert nt.add_comment(coll, user_id=USER_ID, note_id=nid, thread_id=tid, author=CC,
                              body="עצרתי: איזו טבלה קודם?", blocks_on_user=True)["ok"]
        _poll_board(tp)
        tp.page.wait_for_selector('[data-testid="thread-blocked-label"]')
        _knock_settle(tp)
        assert len(tp.comments(nid)) == 3
        [label] = tp.page.evaluate(KNOCK_LABEL_JS, nid)
        assert label["comment"] == _doc(db, tid)["comments"][-1]["id"]
        assert tp.page.evaluate("() => window.__knockPops") == ["sticky-thread-blocked"]
        assert "loading" not in tp.page.evaluate("() => window.__panelStates")
        assert tp.panel_input(nid).input_value() == "טיוטה באמצע"
        assert tp.page.evaluate("() => document.activeElement.classList.contains('sticky-thread-input')")
        _assert_clean(tp)


def test_a_second_comment_that_lands_while_the_quiet_reload_waits_still_reaches_the_open_panel(
        wired_mongo, admin_live_server, chromium_executable):
    """המרוץ מהריוויו: החלונית פתוחה, תגובה ראשונה מבחוץ מפעילה טעינה שקטה, והתשובה שלה — שהשרת כבר ענה עליה, עם
    התגובה הראשונה בלבד — מתעכבת. בזמן הזה נוחתת תגובה שנייה, מסומנת "עצר ומחכה לך", והדגימה מחילה את התקצירים שלה.
    כשהתשובה המעוכבת מגיעה, החלונית אינה נשארת עליה: החוב שנרשם בזמן ההמתנה (``open.reloadWanted``) נפרע, והתגובה
    השנייה מגיעה לחלונית — עם התווית — בלי רענון."""
    db = wired_mongo.get_db()
    coll = db[nt.NOTE_THREADS_COLLECTION]
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=300, y=240, w=300)
        tid = _thread(db, nid, (USER, "אפשר להתחיל?", 10), (CC, "כן, מתחיל.", 9))
        tp.goto(f"/boards/{board}")
        _knock_row(tp, nid, 1)
        tp.bubble(nid, tid).click()
        tp.wait_panel(nid, "open", 2)

        # התשובה נקראת מהשרת ברגע הבקשה (``route.fetch``), ומוחזקת עד שהבדיקה משחררת אותה.
        held = []
        thread_url = f"**/api/sticky-notes/note/{nid}/threads/{tid}"
        tp.page.route(thread_url, lambda route: held.append((route, route.fetch())))
        assert nt.add_comment(coll, user_id=USER_ID, note_id=nid, thread_id=tid, author=CC,
                              body="העברתי את הטבלה הראשונה.")["ok"]
        _poll_board(tp)
        for _ in range(200):
            if held:
                break
            tp.page.wait_for_timeout(25)
        assert len(held) == 1, "הטעינה השקטה לא יצאה"
        tp.page.unroute(thread_url)

        assert nt.add_comment(coll, user_id=USER_ID, note_id=nid, thread_id=tid, author=CC,
                              body="עצרתי: למחוק את הטבלה הישנה?", blocks_on_user=True)["ok"]
        _poll_board(tp)
        # התקצירים של התגובה השנייה הוחלו — הבועה מציגה 4 — כשהתשובה הראשונה עוד מוחזקת.
        poll(tp.page, "([nid, tid]) => document.querySelector("
                      "`.sticky-note[data-note-id=\"${nid}\"] > .sticky-threads [data-thread-id=\"${tid}\"]`)"
                      "?.textContent.trim() === '4'", "התקצירים של התגובה השנייה הוחלו", [nid, tid])
        assert len(tp.comments(nid)) == 2

        route, response = held[0]
        route.fulfill(response=response)
        tp.page.wait_for_selector('[data-testid="thread-blocked-label"]', timeout=10000)
        _knock_settle(tp)
        assert len(tp.comments(nid)) == 4
        _assert_clean(tp)


def test_reduced_motion_keeps_the_marks_still(wired_mongo, admin_live_server, chromium_executable):
    """מי שביקש פחות תנועה: בלי דפיקות ובלי קפיצת הכניסה — ``animation: none`` מפורש, כי הכלל הגלובלי רק מקצר את
    המשך של אנימציה אינסופית. הנקודה, "עצר ומחכה לך" בשם הנגיש והתווית בחלונית נשארים במקומם."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        tp.page.emulate_media(reduced_motion="reduce")
        board = _board(tp)
        nid = _board_note(tp, board, x=300, y=240, w=300)
        tid = _blocked_thread(db, nid)
        tp.goto(f"/boards/{board}")
        [slot] = _knock_row(tp, nid, 1)
        assert slot["knocking"] and (slot["bubbleAnim"], slot["dotAnim"]) == ("none", "none")
        assert slot["label"].endswith("עצר ומחכה לך")
        assert tp.page.evaluate(KNOCKS_JS) == []
        tp.bubble(nid, tid).click()
        tp.page.wait_for_selector('[data-testid="thread-blocked-label"]')
        [label] = tp.page.evaluate(KNOCK_LABEL_JS, nid)
        assert label["text"] == "עצר ומחכה לך" and label["dotAnim"] == "none"
        _assert_clean(tp)


@pytest.mark.parametrize("theme", ["classic", "dark", "rose-pine-dawn", "high-contrast"])
def test_the_label_is_readable_and_the_ring_shows_in_every_theme(
        theme, wired_mongo, admin_live_server, chromium_executable):
    """התווית בחלונית בדיו של החלונית — עומדת ב-4.5:1 על הכרטיס של CC בכל ערכה. והטבעת המתרחבת של הנקודה שעל הבועה
    יושבת על רקע הלוח (``--bg-primary``) ונבדלת ממנו: בשיא שלה האדום שקוף-למחצה, ונמדד בפיקסל שבינה לבין הבועה."""
    db = wired_mongo.get_db()
    with threads_page(admin_live_server, chromium_executable, db) as tp:
        board = _board(tp)
        nid = _board_note(tp, board, x=300, y=240, w=300)
        tid = _blocked_thread(db, nid)
        tp.goto(f"/boards/{board}")
        tp.page.evaluate("(t) => { document.documentElement.setAttribute('data-theme', t); }", theme)
        _knock_row(tp, nid, 1)
        # השיא של הטבעת — 1.4% מהמחזור (אטימות .55, רדיוס 0) מול 6% (באמצע ההתרחבות): הפיקסל שליד הנקודה משתנה.
        dot = f'.sticky-note[data-note-id="{nid}"] .sticky-thread-slot.is-knocking .sticky-thread-waiting'
        ring = _transform_at(tp, dot, 0.04)
        assert ring["shadow"].startswith("rgba(255, 93, 79,"), ring
        assert not ring["shadow"].startswith("rgba(255, 93, 79, 0)"), ring
        tp.bubble(nid, tid).click()
        tp.page.wait_for_selector('[data-testid="thread-blocked-label"]')
        _knock_settle(tp)
        measured = dict(tp.page.evaluate(CONTRAST_JS, nid))
        assert measured["cc .sticky-thread-blocked-text"] >= 4.5, measured
        _assert_clean(tp)
