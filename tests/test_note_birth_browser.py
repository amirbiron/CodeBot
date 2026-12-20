"""פתק חדש יוצא מ-➕ ומ"הוסיפו פתק ראשון" — בכרומיום, מול הוובאפ האמיתי **ומונגו אמיתי**, בלוח.

**מה נמדד:** התנועה (``_growNoteFrom`` ב-``sticky-notes.js``, ``springFromRect`` ו-``MOTION.noteBirth`` ב-
``utils/animations.js``) נעצרת מיד כשהשכבה שלה נכנסת לעמוד (``document.getAnimations()`` ו-``pause``), וכל רגע בה נמדד
אחרי ``currentTime``: ההעתק מתחיל בדיוק על הפתק הקדמי שבאייקון, הפינות מרובעות בשיא, ובסוף הוא בדיוק על הפתק. ואחרי
הסוף — הפתק במקומו, בגודלו וברדיוס שלו, בלי אנימציה, ובלי שכבה; המסד מחזיק את מה שמוצג, גם אחרי גרירה שהתחילה באמצע.
ובנוסף: היציאה נראית מחוץ למשטח של הלוח ואינה פותחת גלילה, חריגה בתנועה אינה משאירה שכבה ואינה מונעת את הפתק, לוח בלי
גלילה אינסופית מקבל את הגובה המלא, פחות תנועה, וההודעות כשפתק לא נוצר.

**ריצות בקרה** — הקוד שלפני השינוי מוגש דרך ``page.route`` במקום ``sticky-notes.js`` האמיתי (``_mutated``), ומראה
שהבדיקה נכשלת בלי מה שהיא בודקת.

**מה לא נבדק כאן:** מכשיר אמיתי ומקלדת וירטואלית אמיתית — אמולציה בכרומיום. דפדפן הריפו ותצוגת ה-HTML — ב-
``tests/test_repo_notes_browser.py`` וב-``tests/test_html_preview_notes_browser.py``.

מדולג כשאין Chromium (``chromium_executable``), או כשאין שרת מונגו נגיש (``mongo_reachable``, כמו
``tests/test_note_board_move_browser.py``). אינו רץ ב-CI — ראו "מה לבדוק, ובמה" ב-
``docs/dev/sticky_notes_extending_ui.rst``.
"""

from __future__ import annotations

import contextlib
import io
import json
import time

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")
pytest.importorskip("pymongo")

from bson import ObjectId  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import poll  # noqa: E402
from _note_threads_harness import insert_board, mongo_reachable, temp_database  # noqa: E402

pytestmark = pytest.mark.skipif(not mongo_reachable(), reason="דורש MONGODB_URL עם שרת מונגו נגיש")

#: המשתמש של ``admin_live_server`` (``ADMIN_USER_IDS=1``).
USER = 1
#: הטאבלט של המשתמש (``USER_TABLET`` ב-``tests/test_offline_notice_browser.py``), וטלפון.
TABLET = {"width": 1472, "height": 920}
PHONE = {"width": 390, "height": 844}
STICKY_JS = "sticky-notes.js"


@pytest.fixture
def db(monkeypatch):
    import webapp.app as app_mod

    with temp_database("codebot_note_birth_browser_") as database:
        monkeypatch.setattr(app_mod, "get_db", lambda: database)
        yield database


def _mutated(page, replacements):
    """מגיש את ``sticky-notes.js`` עם ``replacements`` — ריצת בקרה. כל קטע חייב להופיע בקובץ פעם אחת בדיוק."""
    from pathlib import Path

    js_dir = Path(__file__).resolve().parent.parent / "webapp" / "static" / "js"
    source = (js_dir / STICKY_JS).read_text(encoding="utf-8")
    for old, new in replacements:
        assert source.count(old) == 1, f"בקרה: הקטע להחלפה לא נמצא פעם אחת: {old[:60]!r}"
        source = source.replace(old, new)

    def serve(route):
        route.fulfill(status=200, content_type="application/javascript", body=source)

    page.route(f"**/static/js/{STICKY_JS}*", serve)


@contextlib.contextmanager
def opened(server, executable, board_id, viewport=TABLET, *, reduced_motion=False, infinite=None, mutations=None):
    """הלוח בכרומיום. ``infinite`` — ההעדפה של הלוח לגלילה אינסופית (``board-infinite:<id>`` ב-``localStorage``)."""
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=executable)
        except Exception as exc:  # pragma: no cover - תלוי בסביבה
            pytest.skip(f"אין Chromium זמין: {exc}")
        try:
            context = browser.new_context(viewport=viewport, locale="he-IL",
                                          reduced_motion="reduce" if reduced_motion else "no-preference")
            context.add_cookies([{"name": "session", "value": server.session_cookie,
                                  "domain": "127.0.0.1", "path": "/"}])
            if infinite is not None:
                key, value = json.dumps("board-infinite:" + board_id), json.dumps("1" if infinite else "0")
                context.add_init_script(f"localStorage.setItem({key}, {value});")
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            if mutations:
                _mutated(page, mutations)
            page.goto(f"{server.base_url}/boards/{board_id}", wait_until="load")
            page.wait_for_selector(".sticky-note-fab")
            page.js_errors = errors
            yield page
        finally:
            browser.close()


#: עוצר את כל האנימציות ברגע שהשכבה של התנועה נכנסת לעמוד — לפני הפריים הראשון שלה (``MutationObserver`` רץ אחרי
#: שהקוד שבנה אותה סיים, ולכן כל האנימציות שלה כבר קיימות). ``__added`` — אילו שכבות נכנסו, גם אחרי שירדו.
#:
#: ``__front`` — המלבן של הפתק הקדמי שבאייקון **באותה משימה** שבה הקוד מדד אותו, לפני שעובר פריים. הלחיצה של הכפתור
#: רצה באותו זמן, ומדידה שלו אחרי ה-``pause`` הגיעה לפעמים לשלב אחר שלה: נמדד בכרומיום 158 ב-20.12.2026 — ההעתק ב-0
#: לא היה על המלבן שנמדד אחר כך בשתיים משש הרצות, ועם המדידה כאן — באפס משש.
HOOK_JS = """() => { window.__birth = null; window.__added = [];
  new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach((n) => {
    if (!n.classList) return;
    window.__added.push(n.className);
    if (n.classList.contains('sticky-note-birth')) {
      const f = document.querySelector('.sticky-note-fab [data-note-origin]').getBoundingClientRect();
      window.__front = { left: f.left, top: f.top, width: f.width, height: f.height };
      document.getAnimations().forEach((a) => a.pause()); window.__birth = n; }
  }))).observe(document.body, { childList: true, subtree: true }); }"""

#: מעביר ל-``ms`` את האנימציות של התנועה — של השכבה ושל הפתק — ומחזיר את מה שעל המסך: ההעתק, הפתק, הפתק הקדמי שבאייקון,
#: והגלילה. **הלחיצה של הכפתור נשארת איפה שעצרה:** המלבן שההעתק יוצא ממנו נמדד באמצעה, באותו רגע שבו הכל נעצר.
AT_JS = """(ms) => { const note = document.querySelector('#boardSurface .sticky-note');
  document.getAnimations().forEach((a) => { const el = a.effect && a.effect.target;
    const ours = el === note || (window.__birth && window.__birth.contains(el));
    if (a.playState === 'paused' && el && ours) a.currentTime = ms; });
  const r = (e) => { if (!e) return null; const b = e.getBoundingClientRect();
    return { left: b.left, top: b.top, width: b.width, height: b.height }; };
  // מה שזז: ההעתק בשכבה — או, בריצת הבקרה שמניעה את הפתק עצמו, הפתק.
  const ghost = (window.__birth && window.__birth.querySelector('.sticky-note')) || note;
  const s = document.getElementById('boardSurface'); const html = document.documentElement;
  return { ghost: r(ghost), note: r(note), front: window.__front,
    surface: r(s), radius: ghost && getComputedStyle(ghost).borderTopLeftRadius,
    noteOpacity: note && getComputedStyle(note).opacity,
    scroll: [s.scrollWidth - s.clientWidth, s.scrollHeight - s.clientHeight,
             html.scrollWidth - html.clientWidth] }; }"""

PLAY_JS = "() => document.getAnimations().forEach((a) => { if (a.playState === 'paused') a.play(); })"

#: המלבן של האלמנט הראשון שמתאים לסלקטור.
RECT_JS = """(sel) => { const b = document.querySelector(sel).getBoundingClientRect();
  return { left: b.left, top: b.top, width: b.width, height: b.height }; }"""

#: הפתק אחרי הסוף: אין שכבה, אין אנימציה על הפתק, ומה שמוצג.
SETTLED_JS = """() => { const note = document.querySelector('#boardSurface .sticky-note');
  if (!note || document.querySelector('.sticky-note-birth') || note.getAnimations().length) return false;
  const b = note.getBoundingClientRect(); const s = document.getElementById('boardSurface');
  const sb = s.getBoundingClientRect();
  const cs = getComputedStyle(note);
  return { ok: true, id: note.dataset.noteId, rect: { left: b.left, top: b.top, width: b.width, height: b.height },
    radius: cs.borderTopLeftRadius, opacity: cs.opacity, animation: cs.animationName, color: cs.backgroundColor,
    left: parseInt(note.style.left, 10), top: parseInt(note.style.top, 10),
    fromSurface: { x: b.left - sb.left - s.clientLeft + s.scrollLeft, y: b.top - sb.top - s.clientTop + s.scrollTop },
    focused: !!(document.activeElement && note.contains(document.activeElement)) }; }"""


def _close(a, b, tol=1.0):
    return all(abs(a[k] - b[k]) <= tol for k in ("left", "top", "width", "height"))


def _start(page, selector=".sticky-note-fab"):
    page.evaluate(HOOK_JS)
    page.click(selector)
    poll(page, "() => !!window.__birth", "השכבה של התנועה נכנסה לעמוד")


def _motion(page):
    return page.evaluate("() => window.AnimUtils.MOTION.noteBirth")


def _pixel(page, x, y):
    from PIL import Image  # מוצמד ב-requirements/base.txt

    return Image.open(io.BytesIO(page.screenshot())).convert("RGB").getpixel((int(x), int(y)))


def _rgb(css):
    return tuple(int(v) for v in css[css.index("(") + 1:css.index(")")].split(",")[:3])


# --- התנועה, רגע אחר רגע ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("viewport", [TABLET, PHONE], ids=["tablet", "phone"])
def test_the_new_note_grows_out_of_the_icon_and_lands_exactly_on_itself(admin_live_server, chromium_executable, db,
                                                                        viewport):
    """ההעתק מתחיל בדיוק על הפתק הקדמי שבאייקון; הפתק עצמו כבר במקומו ושקוף; בשיא — פינות מרובעות וגדול מהסופי; ובסוף —
    בדיוק על הפתק. אחרי הסוף: אין שכבה, אין אנימציה על הפתק, הרדיוס שלו, ``noteAppear`` כבויה (ולא חוזרת), הפוקוס בו,
    והמסד מחזיק את מה שמוצג."""
    board = insert_board(db, USER, "יציאה")
    with opened(admin_live_server, chromium_executable, board, viewport) as page:
        _start(page)
        t = _motion(page)
        first = page.evaluate(AT_JS, 0)
        assert _close(first["ghost"], first["front"]), first
        assert first["noteOpacity"] == "0", first
        peak = page.evaluate(AT_JS, t["peakAt"])
        assert peak["radius"] == "0px", peak
        assert peak["ghost"]["width"] > peak["note"]["width"] and peak["ghost"]["height"] > peak["note"]["height"], peak
        last = page.evaluate(AT_JS, t["duration"] - 0.5)
        assert _close(last["ghost"], last["note"]), last
        page.evaluate(PLAY_JS)
        end = poll(page, SETTLED_JS, "הפתק נח, והשכבה ירדה")
        assert end["radius"] == "10px" and end["opacity"] == "1" and end["animation"] == "none", end
        assert _close(end["rect"], last["note"]), (end, last)
        assert end["focused"], end
        assert page.js_errors == []
    saved = db.sticky_notes.find_one({"_id": ObjectId(end["id"])})
    assert (saved["position_x"], saved["position_y"]) == (end["left"], end["top"]), saved
    assert (round(end["fromSurface"]["x"]), round(end["fromSurface"]["y"])) == (end["left"], end["top"]), end


def test_the_exit_shows_outside_the_board_surface_and_opens_no_scrollbar(admin_live_server, chromium_executable, db):
    """➕ יושב מול החלון, מחוץ למשטח של הלוח (בטאבלט של המשתמש הפתק הקדמי שבאייקון ב-x≈10, והמשטח מתחיל ב-104). בנקודה
    שבין הכפתור לקצה המשטח רואים את הנייר של הפתק, ואף מידת גלילה — של המשטח ושל העמוד — אינה משתנה לאורך התנועה.

    **ריצת בקרה:** הפתק עצמו מונפש בתוך המשטח, במקום העתק בשכבה צפה — שם הנקודה אינה בצבע הנייר, והמשטח נגלל לרוחב."""
    def run(mutations):
        board = insert_board(db, USER, "חיתוך")
        with opened(admin_live_server, chromium_executable, board, mutations=mutations) as page:
            _start(page)
            t = _motion(page)
            samples = [page.evaluate(AT_JS, ms) for ms in range(0, t["duration"], 50)]
            # הרגע הראשון שבו מרכז ההעתק כבר מחוץ לכפתור ועדיין מחוץ למשטח — כאן החיתוך היה מסתיר אותו.
            point = None
            for ms in range(0, t["duration"], 10):
                m = page.evaluate(AT_JS, ms)
                g, f, s = m["ghost"], m["front"], m["surface"]
                x, y = g["left"] + g["width"] / 2, g["top"] + g["height"] / 2
                if x > f["left"] + f["width"] + 8 and x < s["left"] - 8:
                    point = (x, y)
                    break
            assert point, "בקרה: אין רגע שבו ההעתק בין הכפתור למשטח — הפריסה השתנתה"
            pixel = _pixel(page, *point)
            page.evaluate(PLAY_JS)
            end = poll(page, SETTLED_JS, "הפתק נח")
            return samples, pixel, _rgb(end["color"])

    samples, pixel, paper = run(None)
    assert pixel == paper, (pixel, paper)
    assert all(s["scroll"] == [0, 0, 0] for s in samples), [s["scroll"] for s in samples]

    control_samples, control_pixel, control_paper = run([
        ("flight = AU.springFromRect(ghost, fromRect, t);", "flight = AU.springFromRect(el, fromRect, t);"),
        ("hold = el.animate([{ opacity: 0 }, { opacity: 0 }], { duration: t.duration });",
         "hold = el.animate([{ opacity: 1 }, { opacity: 1 }], { duration: t.duration });"),
        ("      frame.appendChild(ghost);\n      this._dialogHost().appendChild(frame);",
         "      this._dialogHost().appendChild(frame);"),
    ])
    assert control_pixel != control_paper, "בקרה: הנייר נראה גם כשהפתק מונפש בתוך המשטח"
    assert any(s["scroll"][0] > 0 for s in control_samples), [s["scroll"] for s in control_samples]


def test_a_drag_that_starts_mid_motion_ends_it_and_saves_what_is_shown(admin_live_server, chromium_executable, db):
    """נגיעה בפתק באמצע התנועה מסיימת אותה מיד — השכבה יורדת והפתק נראה — והגרירה שאחריה נשמרת במקום שמוצג."""
    board = insert_board(db, USER, "גרירה")
    with opened(admin_live_server, chromium_executable, board) as page:
        _start(page)
        page.evaluate(AT_JS, 200)
        header = page.evaluate("""() => {
          const h = document.querySelector('#boardSurface .sticky-note .sticky-note-header');
          const b = h.getBoundingClientRect(); return [b.left + 30, b.top + b.height / 2]; }""")
        page.mouse.move(*header)
        page.mouse.down()
        state = page.evaluate("""() => ({ layer: !!document.querySelector('.sticky-note-birth'),
          opacity: getComputedStyle(document.querySelector('#boardSurface .sticky-note')).opacity })""")
        assert state == {"layer": False, "opacity": "1"}, state
        page.mouse.move(header[0] + 140, header[1] + 90, steps=6)
        page.mouse.up()
        end = poll(page, SETTLED_JS, "הפתק נח אחרי הגרירה")
        deadline = time.monotonic() + 10
        saved = None
        while time.monotonic() < deadline:
            saved = db.sticky_notes.find_one({"_id": ObjectId(end["id"])})
            if saved and (saved.get("position_x"), saved.get("position_y")) == (end["left"], end["top"]):
                break
            time.sleep(0.2)
        assert (saved["position_x"], saved["position_y"]) == (end["left"], end["top"]), (saved, end)
        assert (round(end["fromSurface"]["x"]), round(end["fromSurface"]["y"])) == (end["left"], end["top"]), end
        assert page.js_errors == []


#: מחכה שני פריימים — המעקב של ההעתק אחרי הפתק (``_followNoteWithGhost``) מודד פעם בפריים.
TWO_FRAMES_JS = "() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))"


def test_a_note_moved_mid_motion_ends_where_it_is(admin_live_server, chromium_executable, db):
    """פתק שזז באמצע התנועה (כמו פתק צף שהמקלדת מזיזה, או גלילה של הגולל שהוא בתוכו) — ההעתק נוחת עליו במקום החדש, ולא
    במקום שבו הפתק היה כשהתנועה התחילה; ואחרי הסוף — בלי שכבה, בלי אנימציה, ובמלבן החדש.

    **ריצת בקרה:** בלי המעקב (``_followNoteWithGhost``) ההעתק נוחת 40 פיקסלים מעל הפתק — והפתק מופיע בקפיצה."""
    def run(mutations):
        board = insert_board(db, USER, "תזוזה")
        with opened(admin_live_server, chromium_executable, board, mutations=mutations) as page:
            _start(page)
            t = _motion(page)
            page.evaluate(AT_JS, 250)
            before = page.evaluate(RECT_JS, "#boardSurface .sticky-note")
            page.evaluate("""() => { const n = document.querySelector('#boardSurface .sticky-note');
              n.style.top = (parseInt(n.style.top, 10) + 40) + 'px'; }""")
            moved = page.evaluate(RECT_JS, "#boardSurface .sticky-note")
            assert abs(moved["top"] - before["top"] - 40) <= 1, ("בקרה: הפתק לא זז", before, moved)
            page.evaluate(TWO_FRAMES_JS)
            last = page.evaluate(AT_JS, t["duration"] - 0.5)
            page.evaluate(PLAY_JS)
            end = poll(page, SETTLED_JS, "הפתק נח")
            assert page.js_errors == []
            return moved, last, end

    moved, last, end = run(None)
    assert _close(last["note"], moved), (last, moved)
    assert _close(last["ghost"], moved), (last, moved)
    assert _close(end["rect"], moved) and end["opacity"] == "1", (end, moved)

    follow = "      this._followNoteWithGhost(el, ghost, box, () => entry.growth === growth);\n"
    _moved, control, _end = run([(follow, "")])
    assert abs(control["ghost"]["top"] - (control["note"]["top"] - 40)) <= 1, control


def test_the_first_note_button_grows_the_note_out_of_itself(admin_live_server, chromium_executable, db):
    """בלוח ריק — "הוסיפו פתק ראשון": ההעתק מתחיל על הכפתור עצמו (המרכז שלו, ובגודלו או מעט קטן ממנו בזמן הלחיצה)."""
    board = insert_board(db, USER, "ריק")
    with opened(admin_live_server, chromium_executable, board) as page:
        page.wait_for_selector("#firstNoteBtn", state="visible")
        btn = page.evaluate(RECT_JS, "#firstNoteBtn")
        _start(page, "#firstNoteBtn")
        first = page.evaluate(AT_JS, 0)
        g = first["ghost"]
        assert abs((g["left"] + g["width"] / 2) - (btn["left"] + btn["width"] / 2)) <= 1, (g, btn)
        assert abs((g["top"] + g["height"] / 2) - (btn["top"] + btn["height"] / 2)) <= 1, (g, btn)
        assert 0.88 * btn["width"] <= g["width"] <= btn["width"] + 1, (g, btn)
        page.evaluate(PLAY_JS)
        poll(page, SETTLED_JS, "הפתק נח")
        assert page.evaluate("() => document.getElementById('boardEmpty').hidden") is True
        assert page.js_errors == []


#: רושם אילו שכבות נכנסו לעמוד ואילו הודעות הוצגו, בלי לעצור דבר.
WATCH_JS = """() => { window.__added = [];
  new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach((n) => {
    if (n.classList) window.__added.push(n.className); })))
  .observe(document.body, { childList: true, subtree: true }); }"""


@pytest.mark.parametrize("broken", ["press", "flight"])
def test_a_motion_that_throws_is_logged_and_the_note_is_still_created_in_place(admin_live_server, chromium_executable,
                                                                               db, broken):
    """התנועה היא קישוט, והיצירה היא המצב: כשהלחיצה של הכפתור או התנועה של הפתק זורקות, החריגה נרשמת בקונסול, הפתק נוצר
    ונראה במקומו ובגודלו, לא מופיעה הודעה שהוא לא נוצר — ולא נשארת שכבה.

    **ריצת בקרה** (רק ל-``flight``): בלי ה-``finally`` שמוריד את השכבה כשהתנועה לא התחילה — ההעתק נשאר מעל הפתק."""
    breaker = {
        "press": "() => { window.AnimUtils.play = () => { throw new Error('press broke'); }; }",
        "flight": "() => { window.AnimUtils.springFromRect = () => { throw new Error('flight broke'); }; }",
    }[broken]

    def run(mutations):
        board = insert_board(db, USER, "חריגה")
        with opened(admin_live_server, chromium_executable, board, mutations=mutations) as page:
            console: list[str] = []
            page.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
            page.evaluate(WATCH_JS)
            page.evaluate(breaker)
            page.click(".sticky-note-fab")
            poll(page, """() => { const n = document.querySelector('#boardSurface .sticky-note');
                return !!n && n.getAnimations().length === 0; }""", "הפתק נכנס")
            page.wait_for_timeout(300)
            state = page.evaluate("""() => { const n = document.querySelector('#boardSurface .sticky-note');
              return { layers: document.querySelectorAll('.sticky-note-birth').length,
                       opacity: getComputedStyle(n).opacity, id: n.dataset.noteId,
                       toasts: [...document.querySelectorAll('.ck-toast')].map((t) => t.textContent.trim()) }; }""")
            return state, console, list(page.js_errors)

    state, console, errors = run(None)
    assert state["layers"] == 0 and state["opacity"] == "1", state
    assert state["toasts"] == [], state
    assert any("motion failed" in line for line in console), console
    assert errors == [], errors
    assert db.sticky_notes.count_documents({"_id": ObjectId(state["id"])}) == 1
    if broken == "flight":
        control, _console, _errors = run([("        if (!flight) frame.remove();\n", "")])
        assert control["layers"] == 1, control


# --- גובה המשטח ---------------------------------------------------------------------------------------------------


def test_a_board_without_infinite_scroll_gets_the_full_height_of_its_lowest_note(
        admin_live_server, chromium_executable, db):
    """לוח בלי גלילה אינסופית — המשטח ארוך עד הפתק התחתון ועוד ``SURFACE_TAIL_PAD``. המדידה רצה בפריים שאחרי הטעינה,
    באמצע ``noteAppear`` (``scale(.9)``), ולכן היא מגובה הפריסה ולא מהמלבן.

    **ריצת בקרה:** ``getBoundingClientRect().height`` כמו קודם — המשטח קצר מהפתק."""
    def run(mutations):
        board = insert_board(db, USER, "גובה")
        oid = ObjectId()
        db.sticky_notes.insert_one({"_id": oid, "user_id": USER, "board_id": board, "content": "תחתון",
                                    "color": "yellow", "mode": "surface", "position_x": 40, "position_y": 1400,
                                    "width": 400, "height": 700})
        with opened(admin_live_server, chromium_executable, board, infinite=False, mutations=mutations) as page:
            page.wait_for_selector(f'.sticky-note[data-note-id="{oid}"]')
            poll(page, f"""() => {{ const n = document.querySelector('.sticky-note[data-note-id="{oid}"]');
                return n.getAnimations().length === 0
                  && !!document.getElementById('boardSurface').style.minHeight; }}""",
                 "הפתק נכנס והמשטח נמדד")
            return page.evaluate(f"""() => {{ const n = document.querySelector('.sticky-note[data-note-id="{oid}"]');
                return {{ minHeight: document.getElementById('boardSurface').style.minHeight,
                          need: parseInt(n.style.top, 10) + n.offsetHeight }}; }}""")

    got = run(None)
    assert got["minHeight"] == f"max(var(--board-fill, 0px), {got['need'] + 24}px)", got
    control = run([("            const h = el.offsetHeight || 0;",
                    "            const h = Math.round(el.getBoundingClientRect().height) || 0;")])
    assert control["minHeight"] != f"max(var(--board-fill, 0px), {control['need'] + 24}px)", control


# --- פחות תנועה, וכשל -----------------------------------------------------------------------------------------------


def test_with_reduced_motion_the_note_enters_as_before_and_the_button_stays_still(
        admin_live_server, chromium_executable, db):
    board = insert_board(db, USER, "פחות")
    with opened(admin_live_server, chromium_executable, board, reduced_motion=True) as page:
        page.evaluate(HOOK_JS)
        page.click(".sticky-note-fab")
        # רק אנימציות של סקריפט (``Animation``): הריחוף מפעיל ``transition`` קיים של ``transform``, שכלל "פחות תנועה"
        # הגלובלי כבר מקצר, ואינו הלחיצה.
        fab_moving = page.evaluate("""() => document.querySelector('.sticky-note-fab').getAnimations()
          .filter((a) => a.constructor.name === 'Animation').length""")
        poll(page, "() => !!document.querySelector('#boardSurface .sticky-note')", "הפתק נכנס")
        state = page.evaluate("""() => ({ layers: window.__added.filter((c) => c.includes('sticky-note-birth')).length,
          animation: getComputedStyle(document.querySelector('#boardSurface .sticky-note')).animationName })""")
        assert fab_moving == 0, fab_moving
        assert state == {"layers": 0, "animation": "noteAppear"}, state
        assert page.js_errors == []


@pytest.mark.parametrize("reduced", [False, True], ids=["motion", "reduced-motion"])
def test_a_note_that_was_not_created_says_why(admin_live_server, chromium_executable, db, reduced):
    """תקרה מלאה — ההודעה שלה; אין רשת — "אין חיבור". בשני המקרים אין פתק ואין שכבה, וגם כשביקשו פחות תנועה."""
    board = insert_board(db, USER, "כשל")
    with opened(admin_live_server, chromium_executable, board, reduced_motion=reduced) as page:
        messages = page.evaluate("() => window.StickyNotesCreateMessages")
        page.evaluate(HOOK_JS)
        page.route("**/api/sticky-notes/board/*", lambda route: route.fulfill(
            status=409, content_type="application/json", body=json.dumps({"ok": False, "error": "note_quota_exceeded"}))
            if route.request.method == "POST" else route.continue_())
        page.click(".sticky-note-fab")
        toast = page.locator(".ck-toast", has_text=messages["note_quota_exceeded"])
        toast.wait_for(state="visible", timeout=10000)
        page.unroute("**/api/sticky-notes/board/*")
        page.route("**/api/sticky-notes/board/*", lambda route: route.abort("internetdisconnected")
                   if route.request.method == "POST" else route.continue_())
        page.click(".sticky-note-fab")
        page.locator(".ck-toast", has_text=messages["network"]).wait_for(state="visible", timeout=10000)
        state = page.evaluate("""() => ({ notes: document.querySelectorAll('#boardSurface .sticky-note').length,
          layers: window.__added.filter((c) => c.includes('sticky-note-birth')).length })""")
        assert state == {"notes": 0, "layers": 0}, state
        assert page.js_errors == []
    assert db.sticky_notes.count_documents({"board_id": board}) == 0
