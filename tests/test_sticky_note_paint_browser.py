"""צבע שנבחר ב-🎨 נזרק מהחלון אל הפתק ונמשך עליו במכחול — בכרומיום, מול ה-CSS וה-JS האמיתיים.

התנועה (``_preparePaintThrow``, ``_throwPaint`` ו-``_coverForPaint`` ב-``sticky-notes.js``, התזמונים
ב-``MOTION.notePaint``)
היא שכבה מעל שינוי שכבר קרה: הפתק בצבע החדש והשמירה יוצאת מיד, וקנבס בצבע **הישן** מכסה אותו עד שהמכחול עובר. לכן
הבדיקות כאן שואלות שלוש שאלות: מה במצב (``style`` והבקשה לשרת), מה על המסך (פיקסלים), ומה נשאר ב-DOM בסוף.

**העמוד** — ``DeletePage`` מ-``tests/test_sticky_note_delete_confirm_browser.py``: ה-CSS של ``base.html`` בסדר
שהוא נטען,
``dark-mode.css`` אחרי ``sticky-notes.css``, ``utils/animations.js``, כל ערכה מובנית וארבע הערכות המיובאות, מסגרת גוללת
וחותכת כמו לוח, ו-``mutations`` — החלפות בקבצים שמוגשים — לריצות הבקרה. **ערכה כהה היא העיקר:** ``dark-mode.css`` שם
``transition`` של ``background-color`` על כל אלמנט בערכות הכהות, ושתי התקלות שנמצאו בבדיקה הידנית היו שקטות לגמרי
בבהירה.

**איך עוצרים את התנועה כדי למדוד אותה:** ``document.getAnimations()`` ו-``pause`` מיד אחרי הלחיצה. המעוף של הטיפה נעצר,
ולכן ``finished`` שלו אינו מגיע, והמכחול אינו מתחיל — הקנבס נשאר בצבע הישן כל עוד צריך. ``play`` ממשיך.

מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``). אינו רץ ב-CI — ראו "מה לבדוק, ובמה" ב-
``docs/dev/sticky_notes_extending_ui.rst``.
"""

from __future__ import annotations

import io
import math

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from test_sticky_note_delete_confirm_browser import THEMES, DeletePage  # noqa: E402
from test_sticky_note_search_browser import browser, note, playwright_instance  # noqa: E402,F401

from sticky_notes_target import NOTE_COLORS  # noqa: E402

#: הצבע של הפתק לפני הבחירה, והצבע שנבחר — רחוקים זה מזה, כדי שפיקסל יגיד בבירור איזה מהם על המסך.
OLD, NEW = "yellow", "blue_light"


def _rgb(color_id):
    h = NOTE_COLORS[color_id]["hex"].lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


#: אילו שכבות של התנועה נוספו לעמוד מאז שהמעקב הותקן — כדי לדעת שהתנועה רצה גם אחרי שהיא נגמרה וירדה.
WATCH_JS = """() => { window.__added = new Set();
  new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach((n) => {
    if (n.classList) n.classList.forEach((c) => window.__added.add(c)); })))
  .observe(document.body, { childList: true, subtree: true });
}"""
ADDED_JS = "() => [...window.__added].filter((c) => c === 'sticky-note-paint' || c === 'sticky-note-throw').sort()"
#: עוצר את המעוף של הטיפה בלבד — מה שמחזיק את המכחול — ומחכה שההעתק של החלון ייעלם, כדי שלא יסתיר את הפתק בצילום.
HOLD_JS = """async () => { const dab = document.querySelector('.sticky-note-throw-dab');
  if (dab) dab.getAnimations().forEach((a) => a.pause());
  const ghost = document.querySelector('.sticky-note-throw-window');
  if (ghost) await Promise.allSettled(ghost.getAnimations().map((a) => a.finished));
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); }"""
PAUSE_JS = "() => document.getAnimations().forEach((a) => a.pause())"
PLAY_JS = "() => document.getAnimations().forEach((a) => a.play())"
RELEASE_JS = "() => document.querySelector('.sticky-note-throw-dab').getAnimations().forEach((a) => a.play())"
LEFT_JS = "() => document.querySelectorAll('.sticky-note-paint, .sticky-note-throw, .sticky-note-throw-window').length"
SETTLED_JS = "() => !document.querySelector('.sticky-note-paint, .sticky-note-throw')"


def _open_picker(np, nid="n1"):
    np.page.click(np.sel(nid, ".sticky-note-color"))
    np.page.wait_for_selector(".sticky-color-modal .sticky-color-card")


def _pick(np, color_id, nid="n1"):
    _open_picker(np, nid)
    np.page.click(f'.sticky-color-modal .sticky-color-swatch[data-color-id="{color_id}"]')


def _pixel(page, x, y):
    from PIL import Image  # מוצמד ב-requirements/base.txt
    return Image.open(io.BytesIO(page.screenshot())).convert("RGB").getpixel((int(x), int(y)))


#: נקודה בגוף הפתק שאין עליה טקסט: מעל הפינה השמאלית התחתונה, רחוק מהקצוות ומהשורות שבראש הפתק.
BODY_POINT_JS = """(nid) => {
  const r = document.querySelector(`.sticky-note[data-note-id="${nid}"]`).getBoundingClientRect();
  return [r.left + 24, r.bottom - 24]; }"""
NOTE = note("n1", "קניות\n- [ ] חלב", w=360, h=300, x=60, y=60, color=OLD)


# --- המצב מיד, והמסך אחר כך --------------------------------------------------------------------------------------

#: מה במצב ומה בקנבס, ברגע שהתנועה נעצרה: ה-``style`` של הפתק, הצבע שיצא לשרת, והפיקסל הרחוק ביותר של הקנבס.
STATE_JS = """(nid) => { const el = document.querySelector(`.sticky-note[data-note-id="${nid}"]`);
  const sent = (window.__requests || []).filter((r) => r.body && r.body.color).map((r) => r.body.color);
  const c = el.querySelector(':scope > .sticky-note-paint');
  const px = c ? [...c.getContext('2d').getImageData(0, 0, 1, 1).data].slice(0, 3) : null;
  return { style: el.style.backgroundColor, sent, canvas: !!c, corner: px }; }"""


@pytest.mark.parametrize("theme", ["classic", "dark"])
def test_the_colour_and_the_save_are_immediate_while_the_screen_still_shows_the_old_paper(browser, theme):  # noqa: F811
    """מיד אחרי הלחיצה: ה-``style`` של הפתק והבקשה לשרת כבר בצבע החדש, ועל המסך — עוד הישן (הקנבס מעל הרקע ומתחת
    לטקסט). בסוף התנועה — החדש על המסך, ושום שכבה לא נשארה."""
    np = DeletePage(browser, [NOTE], theme=theme)
    try:
        np.page.evaluate(WATCH_JS)
        _pick(np, NEW)
        np.page.evaluate(HOLD_JS)
        np.page.wait_for_function("() => (window.__requests || []).some((r) => r.body && r.body.color)")
        state = np.page.evaluate(STATE_JS, "n1")
        assert state["style"] == "rgb({}, {}, {})".format(*_rgb(NEW)), state
        assert state["sent"] == [NEW], state
        assert state["canvas"] and tuple(state["corner"]) == _rgb(OLD), state
        point = np.page.evaluate(BODY_POINT_JS, "n1")
        assert _pixel(np.page, *point) == _rgb(OLD)
        np.page.evaluate(RELEASE_JS)
        np.page.wait_for_function(SETTLED_JS, timeout=5000)
        assert _pixel(np.page, *point) == _rgb(NEW)
        assert np.page.evaluate(LEFT_JS) == 0
        assert not np.errors, np.errors
    finally:
        np.close()


@pytest.mark.parametrize("theme", THEMES)
def test_in_every_theme_the_paint_runs_and_ends_in_the_chosen_colour(browser, theme):  # noqa: F811
    """בכל ערכה מובנית ובארבע המיובאות: התנועה רצה (הקנבס והשכבה נוספו), ומסתיימת בצבע שנבחר על המסך, בלי שום שארית."""
    np = DeletePage(browser, [NOTE], theme=theme)
    try:
        np.page.evaluate(WATCH_JS)
        _pick(np, NEW)
        np.page.wait_for_function(SETTLED_JS, timeout=5000)
        assert np.page.evaluate(ADDED_JS) == ["sticky-note-paint", "sticky-note-throw"]
        assert _pixel(np.page, *np.page.evaluate(BODY_POINT_JS, "n1")) == _rgb(NEW)
        assert np.page.evaluate(LEFT_JS) == 0
        assert not np.errors, np.errors
    finally:
        np.close()


# --- שתי התקלות של הערכה הכהה ------------------------------------------------------------------------------------

#: הצבע של הטיפה באמצע המעוף, כמו שהוא מצויר — ``fill`` המחושב של ה-``path``.
DROP_FILL_JS = """() => { const p = document.querySelector('.sticky-note-throw-dab path');
  return p ? getComputedStyle(p).fill : null; }"""
#: התקלה הראשונה: הצבע החדש נקרא מהמסך אחרי ההחלפה. בערכה כהה ה-``transition`` עוד מחזיר את הישן, והתנועה אינה רצה.
NEW_FROM_THE_SCREEN = {"js/sticky-notes.js": [(
    "            this._throwPaint(el, t, before, after, finger, ghost);",
    "            const seen = getComputedStyle(el).backgroundColor.match(/\\d+/g).slice(0, 3).map(Number);\n"
    "            if (seen.join() === before.join()) return;\n"
    "            this._throwPaint(el, t, before, seen, finger, ghost);")]}
#: התקלה השנייה: הטיפה בלי ``fill`` מונפש משלה — עפה בצבע שהיא יורשת, ולא בצבע שנבחר.
DROP_WITHOUT_ITS_FILL = {"js/sticky-notes.js": [("        shape.animate(frames.tint, timing);\n", "")]}


def _is_the_chosen_colour_thickened(fill, color_id):
    """``fill`` הוא הצבע שנבחר "מוכפל בעצמו" — ``255 * (c / 255) ** thick`` בכל ערוץ, באותו ``thick`` (``throwFrames``).

    ``thick`` נגזר מהערוץ שהכי רחוק מ-255, ושני האחרים נבדקים מולו. טיפה שחורה, או בגוון אחר, אינה עוברת."""
    got = [int(v) for v in fill[fill.index("(") + 1:fill.index(")")].split(",")]
    want = _rgb(color_id)
    k = min(range(3), key=lambda i: want[i])
    if not 0 < got[k] < 255:
        return False
    thick = math.log(got[k] / 255) / math.log(want[k] / 255)
    return 1.5 <= thick <= 4.1 and all(abs(255 * (w / 255) ** thick - g) <= 2 for w, g in zip(want, got))


@pytest.mark.parametrize("variant", ["the-code", "control-new-colour-from-the-screen", "control-drop-without-its-fill"])
def test_in_a_dark_theme_the_paint_runs_and_the_drop_flies_in_the_chosen_colour(browser, variant):  # noqa: F811
    """ערכה כהה: הקנבס נוסף (התנועה רצה), והטיפה באמצע המעוף היא הצבע שנבחר, עבה — לא כהה ולא בגוון אחר.

    ריצות הבקרה מחזירות כל אחת תקלה אחת מהבדיקה הידנית, ונכשלות בדיוק בה: צבע חדש שנקרא מהמסך — התנועה אינה רצה;
    טיפה בלי ``fill`` משלה — היא עפה שחורה."""
    mutations = {"control-new-colour-from-the-screen": NEW_FROM_THE_SCREEN,
                 "control-drop-without-its-fill": DROP_WITHOUT_ITS_FILL}.get(variant, {})
    np = DeletePage(browser, [NOTE], theme="dark", mutations=mutations)
    try:
        np.page.evaluate(WATCH_JS)
        _pick(np, "pink_light")
        np.page.wait_for_timeout(60)
        np.page.evaluate(PAUSE_JS)
        ran = "sticky-note-paint" in np.page.evaluate(ADDED_JS)
        fill = np.page.evaluate(DROP_FILL_JS)
        drop_ok = bool(fill) and _is_the_chosen_colour_thickened(fill, "pink_light")
        if variant == "the-code":
            assert ran and drop_ok, (ran, fill)
        elif variant == "control-new-colour-from-the-screen":
            assert not ran, "בקרה: בערכה כהה הצבע במסך עוד ישן, והתנועה אינה רצה"
        else:
            assert ran and not drop_ok, ("בקרה: הטיפה בלי fill משלה אינה בצבע שנבחר", fill)
        assert not np.errors, np.errors
    finally:
        np.close()


#: הצבע הישן נקרא מהמסך — כמו בפתק עד המימוש. בבחירה שנייה מהירה בערכה כהה ה-``transition`` עוד באמצע.
OLD_FROM_THE_SCREEN = {"js/sticky-notes.js": [(
    "        const before = hexToRgb(noteColorHex(entry.data.color));",
    "        const before = getComputedStyle(el).backgroundColor.match(/\\d+/g).slice(0, 3).map(Number);")]}
FIRST_CANVAS_PIXEL_JS = """(nid) => {
  const c = document.querySelector(`.sticky-note[data-note-id="${nid}"] > .sticky-note-paint`);
  return c ? [...c.getContext('2d').getImageData(c.width - 1, c.height - 1, 1, 1).data].slice(0, 3) : null; }"""


@pytest.mark.parametrize("variant", ["the-code", "control-old-colour-from-the-screen"])
def test_a_second_quick_pick_in_a_dark_theme_starts_from_the_first_chosen_colour(browser, variant):  # noqa: F811
    """בחירה שנייה באמצע התנועה: הקנבס הקודם יורד, והחדש נולד בצבע שנבחר בפעם הראשונה — בדיוק, ולא בגוון ביניים.

    ריצת הבקרה קוראת את הצבע הישן מהמסך. בערכה כהה ה-``transition`` של ``dark-mode.css`` עוד באמצע בבחירה השנייה,
    והקנבס נולד בצבע שלא היה על הפתק. נמדד כאן — זו הסיבה שהצבע הישן נלקח מהרשומה (``_preparePaintThrow``)."""
    mutations = OLD_FROM_THE_SCREEN if variant != "the-code" else {}
    np = DeletePage(browser, [NOTE], theme="dark", mutations=mutations)
    try:
        _pick(np, NEW)
        _pick(np, "pink_light")
        np.page.evaluate(PAUSE_JS)
        assert np.page.evaluate("() => document.querySelectorAll('.sticky-note-paint').length") == 1
        first = tuple(np.page.evaluate(FIRST_CANVAS_PIXEL_JS, "n1"))
        assert (first == _rgb(NEW)) is (variant == "the-code"), (first, _rgb(NEW))
        np.page.evaluate(PLAY_JS)
        np.page.wait_for_function(SETTLED_JS, timeout=5000)
        assert _pixel(np.page, *np.page.evaluate(BODY_POINT_JS, "n1")) == _rgb("pink_light")
        assert not np.errors, np.errors
    finally:
        np.close()


# --- פחות תנועה, מקלדת, ומה שקורה כשמשהו יורד באמצע --------------------------------------------------------------

def test_reduced_motion_changes_the_colour_at_once_without_any_layer(browser):  # noqa: F811
    """מי שביקש פחות תנועה מקבל את אותו שינוי, בלי אף שכבה. בערכה בהירה, כי בכהה ``dark-mode.css`` מעביר את
    ``background-color`` של הפתק ב-``transition`` משלו — עוד לפני התנועה הזו, ובלי קשר אליה."""
    np = DeletePage(browser, [NOTE], theme="classic", reduced_motion=True)
    try:
        np.page.evaluate(WATCH_JS)
        _pick(np, NEW)
        assert np.page.evaluate(ADDED_JS) == []
        assert _pixel(np.page, *np.page.evaluate(BODY_POINT_JS, "n1")) == _rgb(NEW)
        assert not np.errors, np.errors
    finally:
        np.close()


#: נקודת המוצא של הטיפה — ה-``translate`` של הפריים הראשון — ונקודת הנחיתה, של האחרון.
FLIGHT_JS = """() => { const dab = document.querySelector('.sticky-note-throw-dab');
  const frames = dab.getAnimations()[0].effect.getKeyframes();
  const at = (f) => /translate\\(([-\\d.e]+)px, ([-\\d.e]+)px\\)/.exec(f.transform).slice(1).map(Number);
  return { from: at(frames[0]), to: at(frames[frames.length - 1]) }; }"""
SWATCH_CENTRE_JS = """(id) => {
  const r = document.querySelector(`.sticky-color-swatch[data-color-id="${id}"]`).getBoundingClientRect();
  return [r.left + r.width / 2, r.top + r.height / 2]; }"""


def test_by_keyboard_the_paint_leaves_from_the_swatch_middle_and_the_focus_returns(browser):  # noqa: F811
    """לחיצת מקלדת אין לה מקום (``detail`` 0), ולכן הצבע יוצא ממרכז המשבצת. המיקוד חוזר ל-🎨, כמו בלי התנועה."""
    np = DeletePage(browser, [NOTE])
    try:
        _open_picker(np)
        centre = np.page.evaluate(SWATCH_CENTRE_JS, NEW)
        np.page.focus(f'.sticky-color-swatch[data-color-id="{NEW}"]')
        np.page.keyboard.press("Enter")
        np.page.evaluate(PAUSE_JS)
        flight = np.page.evaluate(FLIGHT_JS)
        assert all(abs(a - b) < 0.5 for a, b in zip(flight["from"], centre)), (flight, centre)
        assert np.page.evaluate("() => document.activeElement.classList.contains('sticky-note-color')")
        assert np.page.evaluate("() => document.querySelectorAll('.sticky-color-modal').length") == 0
        np.page.evaluate(PLAY_JS)
        np.page.wait_for_function(SETTLED_JS, timeout=5000)
        assert not np.errors, np.errors
    finally:
        np.close()


@pytest.mark.parametrize("gone", ["the-note", "the-layer"])
def test_something_removed_mid_flight_leaves_nothing_behind(browser, gone):  # noqa: F811
    """הפתק יורד באמצע המעוף — אין שגיאות, והשכבה יורדת. השכבה יורדת באמצע המעוף (מישהו ניקה את המארח) — הקנבס, שמסתיר
    את הצבע החדש, יורד בכל זאת: ההמתנה היחידה שלו היא לסוף של אנימציה שמסתיימת מעצמה."""
    np = DeletePage(browser, [NOTE])
    try:
        _pick(np, NEW)
        target = np.sel("n1") if gone == "the-note" else ".sticky-note-throw"
        np.page.evaluate("(s) => document.querySelector(s).remove()", target)
        np.page.wait_for_function(SETTLED_JS, timeout=5000)
        assert np.page.evaluate(LEFT_JS) == 0
        if gone == "the-layer":
            assert _pixel(np.page, *np.page.evaluate(BODY_POINT_JS, "n1")) == _rgb(NEW)
        assert not np.errors, np.errors
    finally:
        np.close()


#: ``animate`` של ה-``path`` זורק — חריגה **אחרי** שהשכבה כבר נוספה לעמוד והקנבס כבר מכסה את הפתק.
BREAK_THE_DROP_JS = "() => { SVGPathElement.prototype.animate = () => { throw new Error('boom'); }; }"
#: הקריאה **השנייה** ל-``animate`` של הטיפה (``svg``) זורקת — הבליעה, שרצה אחרי הנחיתה, ב-``finished.then``.
BREAK_THE_LANDING_JS = """() => { const real = Element.prototype.animate; let calls = 0;
  SVGSVGElement.prototype.animate = function (...args) {
    calls += 1; if (calls === 2) throw new Error('boom'); return real.apply(this, args); }; }"""
#: ריצת הבקרה לחריגה באמצע: ה-``catch`` של ``_throwPaint`` אינו מוריד את השכבה.
KEEP_THE_LAYER = {"js/sticky-notes.js": [(
    "      } catch (err) {\n        layer.remove();\n        throw err;\n      }",
    "      } catch (err) {\n        throw err;\n      }")]}
#: ריצת הבקרה לחריגה בנחיתה: הבליעה בלי ``try`` משלה.
NO_GUARD_ON_LANDING = {"js/sticky-notes.js": [(
    "          try {\n"
    "            this._removeWhenDone(layer, dab.animate([{ opacity: 1 }, { opacity: 0 }],\n"
    "              { duration: t.absorb, fill: 'forwards', easing: 'ease-in' }));\n"
    "          } catch (err) {\n"
    "            console.warn('sticky note: the drop could not fade into the note; the layer is removed', err);\n"
    "            layer.remove();\n"
    "          }",
    "          this._removeWhenDone(layer, dab.animate([{ opacity: 1 }, { opacity: 0 }],\n"
    "            { duration: t.absorb, fill: 'forwards', easing: 'ease-in' }));")]}
#: איפה החריגה: ההזרקה, האזהרה שהקוד רושם, וריצת הבקרה שמוותרת על הטיפול בה.
FAILURES = {
    "in-flight": (BREAK_THE_DROP_JS, "the paint could not run", KEEP_THE_LAYER),
    "on-landing": (BREAK_THE_LANDING_JS, "the drop could not fade", NO_GUARD_ON_LANDING),
}
LEFT_CLASSES_JS = ("() => [...document.querySelectorAll('.sticky-note-paint, .sticky-note-throw')]"
                   ".map((n) => n.className.baseVal === undefined ? n.className : n.className.baseVal)")


@pytest.mark.parametrize("variant", ["the-code", "control-layer-stays"])
@pytest.mark.parametrize("where", list(FAILURES))
def test_an_exception_inside_the_throw_leaves_the_new_colour_and_nothing_else(browser, where, variant):  # noqa: F811
    """חריגה באמצע הזריקה, או בבליעה אחרי הנחיתה: הצבע כבר נשמר, ולכן מה שנשאר על המסך הוא הצבע החדש — בלי הקנבס
    בצבע הישן, בלי ההעתק העמום של החלון ובלי הטיפה. החריגה נרשמת (``console.warn``) ואינה עולה לעמוד. ריצת הבקרה
    מוותרת על הטיפול בה, והשכבה נשארת על המסך: באמצע — ההעתק של החלון; בנחיתה — הטיפה, בנקודת הנחיתה."""
    inject, warning, control = FAILURES[where]
    np = DeletePage(browser, [NOTE], theme="classic", mutations=control if variant != "the-code" else {})
    warnings = []
    np.page.on("console", lambda m: warnings.append(m.text) if m.type == "warning" else None)
    try:
        np.page.evaluate(inject)
        _pick(np, NEW)
        style = np.page.evaluate(
            "() => document.querySelector('.sticky-note[data-note-id=\"n1\"]').style.backgroundColor")
        assert style == "rgb({}, {}, {})".format(*_rgb(NEW))
        if variant == "the-code":
            np.page.wait_for_function(SETTLED_JS, timeout=5000)
            assert np.page.evaluate(LEFT_CLASSES_JS) == []
            assert any(warning in w for w in warnings), warnings
            assert _pixel(np.page, *np.page.evaluate(BODY_POINT_JS, "n1")) == _rgb(NEW)
            assert not np.errors, np.errors
        else:
            np.page.wait_for_timeout(1500)
            left = np.page.evaluate(LEFT_CLASSES_JS)
            assert left == ["sticky-note-throw"], ("בקרה: בלי טיפול בחריגה השכבה נשארת", left)
    finally:
        np.close()


CANCEL_FLIGHT_JS = "() => document.querySelector('.sticky-note-throw-dab').getAnimations()[0].cancel()"
#: ריצת הבקרה: מעוף שבוטל מוריד את השכבה ואינו מתחיל את המכחול.
NO_BRUSH_ON_CANCEL = {"js/sticky-notes.js": [("        }, () => { start(); layer.remove(); });",
                                              "        }, () => { layer.remove(); });")]}


@pytest.mark.parametrize("variant", ["the-code", "control-no-brush-on-cancel"])
def test_a_cancelled_flight_still_runs_the_brush(browser, variant):  # noqa: F811
    """מעוף שבוטל (``cancel`` דוחה את ``finished`` — ``_removeWhenDone``) מוריד את השכבה ומתחיל את המכחול בכל זאת, כי
    הקנבס מכסה את הצבע החדש עד שהמכחול גומר. ריצת הבקרה אינה מתחילה אותו, והקנבס בצבע הישן נשאר על הפתק."""
    np = DeletePage(browser, [NOTE], theme="classic", mutations=NO_BRUSH_ON_CANCEL if variant != "the-code" else {})
    try:
        _pick(np, NEW)
        np.page.evaluate(CANCEL_FLIGHT_JS)
        point = np.page.evaluate(BODY_POINT_JS, "n1")
        if variant == "the-code":
            np.page.wait_for_function(SETTLED_JS, timeout=5000)
            assert _pixel(np.page, *point) == _rgb(NEW)
            assert not np.errors, np.errors
        else:
            np.page.wait_for_timeout(1500)
            assert np.page.evaluate(LEFT_CLASSES_JS) == ["sticky-note-paint"]
            assert _pixel(np.page, *point) == _rgb(OLD)
    finally:
        np.close()


#: הבחירה המקומית יצאה מהתור (השמירה חזרה) — מכאן ``_applyRemoteColor`` מחיל צבע שהגיע ממקום אחר.
SAVED_JS = ("() => { const p = window.__mgr._pending.get('n1');"
            " return !(p && Object.prototype.hasOwnProperty.call(p, 'color')); }")
#: ``_applyRemoteColor`` — המקום שכל צבע ממכשיר אחר או מ-MCP עובר בו (הדגימה, הטעינה והפיוס קוראים לו).
REMOTE_COLOUR_JS = "(c) => window.__mgr._applyRemoteColor(window.__mgr.notes.get('n1'), c)"
#: ריצת הבקרה: הצבע שהגיע אינו מוריד את הקנבס.
COVER_STAYS = {"js/sticky-notes.js": [(
    "        this._removePaintCover(entry.el);\n        this._syncDeleteConfirm(entry.el);",
    "        this._syncDeleteConfirm(entry.el);")]}


@pytest.mark.parametrize("variant", ["the-code", "control-cover-stays"])
def test_a_colour_from_elsewhere_during_the_paint_shows_at_once(browser, variant):  # noqa: F811
    """צבע שהגיע ממכשיר אחר באמצע התנועה, אחרי שהבחירה כבר נשמרה: הוא נראה מיד, כמו בלי התנועה — הקנבס בצבע הישן יורד,
    והמכחול אינו צובע מעליו את הצבע שנבחר. ריצת הבקרה משאירה את הקנבס, והצבע שהגיע מוסתר מתחתיו."""
    np = DeletePage(browser, [NOTE], theme="classic", mutations=COVER_STAYS if variant != "the-code" else {})
    try:
        _pick(np, NEW)
        np.page.evaluate(HOLD_JS)
        np.page.wait_for_function(SAVED_JS, timeout=5000)
        assert np.page.evaluate(REMOTE_COLOUR_JS, "pink_light") is True
        point = np.page.evaluate(BODY_POINT_JS, "n1")
        if variant == "the-code":
            assert np.page.evaluate(LEFT_CLASSES_JS) == ["sticky-note-throw"]
            assert _pixel(np.page, *point) == _rgb("pink_light")
            np.page.evaluate(RELEASE_JS)
            np.page.wait_for_function(SETTLED_JS, timeout=5000)
            assert _pixel(np.page, *point) == _rgb("pink_light")
            assert not np.errors, np.errors
        else:
            assert _pixel(np.page, *point) == _rgb(OLD), "בקרה: הקנבס מסתיר את הצבע שהגיע"
    finally:
        np.close()


# --- איפה הצבע נוחת ----------------------------------------------------------------------------------------------

#: מסגרת גוללת וחותכת מעל המשטח, כמו ``.board-surface`` בלוח, שמסתירה את החלק התחתון של הפתק — הצד שבו האצבע נמצאת
#: (החלון במרכז המסך, מתחת למסגרת).
CLIP_FRAME = "overflow:auto; height:300px; margin-top:100px;"
TALL_SURFACE = "position:relative; height:1400px;"
FRAME_JS = """() => { const s = document.getElementById('clipFrame'); const r = s.getBoundingClientRect();
  return { top: r.top + s.clientTop, bottom: r.top + s.clientTop + s.clientHeight }; }"""
#: ריצת הבקרה: ``_fixedLayerClip`` מחזיר את כל אזור התצוגה, בלי החיתוך של הלוח.
WHOLE_VIEWPORT_LANDING = {"js/sticky-notes.js": [(
    "return this._clipBoxOf(el, { left: 0, top: 0, right: html.clientWidth, bottom: html.clientHeight });",
    "return { left: 0, top: 0, right: html.clientWidth, bottom: html.clientHeight };")]}


@pytest.mark.parametrize("clipped", [True, False], ids=["the-code", "control-without-the-clip"])
def test_in_a_scrolled_board_the_paint_lands_where_the_note_is_seen(browser, clipped):  # noqa: F811
    """פתק שהחלק התחתון שלו גלול מחוץ ללוח: הצבע נוחת בחלק הגלוי (``_fixedLayerClip``), ``inset`` לפחות מהקצה — ולא מתחת
    לסרגל, היכן שאיש לא רואה אותו. ריצת הבקרה מוותרת על החיתוך, ונוחתת בחלק המוסתר."""
    n = note("n1", "שורה\n" * 10, w=360, h=320, x=60, y=250, color=OLD)
    np = DeletePage(browser, [n], surface_style=TALL_SURFACE, wrap_style=CLIP_FRAME,
                    mutations={} if clipped else WHOLE_VIEWPORT_LANDING)
    try:
        frame = np.page.evaluate(FRAME_JS)
        box = np.page.evaluate("() => { const r = document.querySelector('.sticky-note[data-note-id=\"n1\"]')"
                               ".getBoundingClientRect(); return { top: r.top, bottom: r.bottom }; }")
        assert box["top"] < frame["bottom"] < box["bottom"], ("בקרה: תחתית הפתק מוסתרת מתחת למסגרת", box, frame)
        _open_picker(np)
        finger = np.page.evaluate(SWATCH_CENTRE_JS, NEW)
        assert finger[1] > frame["bottom"], "בקרה: האצבע מתחת למסגרת, בצד המוסתר"
        np.page.click(f'.sticky-color-modal .sticky-color-swatch[data-color-id="{NEW}"]')
        np.page.evaluate(PAUSE_JS)
        landing_y = np.page.evaluate(FLIGHT_JS)["to"][1]
        seen = box["top"] <= landing_y <= frame["bottom"]
        assert seen is clipped, (landing_y, frame, box)
    finally:
        np.close()


#: הראש של הטיפה בסוף המעוף, על המסך: מרכז העיגול שבקצה הימני של הצורה (``x`` 62–78 ב-``viewBox``), מהמלבן של ה-``path``
#: אחרי ה-``transform``. ``getBoundingClientRect`` של צורה מסובבת הוא מלבן שמכיל אותה, ולכן נבדק שהנקודה בתוכו.
DAB_AT_THE_END_JS = """() => { const dab = document.querySelector('.sticky-note-throw-dab');
  const a = dab.getAnimations()[0]; a.pause(); a.currentTime = a.effect.getTiming().duration - 1;
  const r = dab.querySelector('path').getBoundingClientRect();
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom }; }"""
LOGICAL_DAB = {"css/sticky-notes.css": [(
    "  position: absolute; left: 0; top: 0; width: 78px; height: 22px;\n  margin: -11px 0 0 -67px;",
    "  position: absolute; inset-inline-start: 0; top: 0; width: 78px; height: 22px;\n  margin: -11px 0 0 -67px;")]}


@pytest.mark.parametrize("direction", ["rtl", "ltr"])
@pytest.mark.parametrize("variant", ["the-code", "control-logical-start"])
def test_the_drop_lands_on_the_landing_point_in_both_layouts(browser, direction, variant):  # noqa: F811
    """הטיפה נוחתת על הנקודה שחושבה, בעמוד מימין לשמאל ובעמוד משמאל לימין (H7): המסלול בפיקסלים של החלון, שנמדדים
    משמאל, ולכן נקודת המוצא בשכבה היא ``left: 0`` הפיזי. ריצת הבקרה כותבת ``inset-inline-start``, ובעמוד מימין לשמאל
    הטיפה נוחתת ברוחב המסך מהנקודה."""
    np = DeletePage(browser, [NOTE], mutations=LOGICAL_DAB if variant != "the-code" else {})
    try:
        np.page.evaluate("(d) => { document.documentElement.dir = d; }", direction)
        _pick(np, NEW)
        np.page.evaluate(PAUSE_JS)
        x, y = np.page.evaluate(FLIGHT_JS)["to"]
        r = np.page.evaluate(DAB_AT_THE_END_JS)
        on_point = r["left"] <= x <= r["right"] and r["top"] <= y <= r["bottom"]
        expected = variant == "the-code" or direction == "ltr"
        assert on_point is expected, (direction, variant, (x, y), r)
    finally:
        np.close()


def test_a_big_note_at_the_edge_does_not_add_scroll(browser):  # noqa: F811
    """פתק של 600×600 בקצה השמאלי: לא הקנבס ולא הטיפה מרחיבים את הגלילה (``.sticky-note-throw`` הוא ``fixed`` עם
    ``overflow: hidden``, והקנבס ממוקם בתוך הפתק)."""
    n = note("n1", "שורה\n" * 10, w=600, h=600, x=0, y=40, color=OLD)
    np = DeletePage(browser, [n], viewport=(700, 900))
    try:
        size = "() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]"
        before = np.page.evaluate(size)
        _pick(np, NEW)
        widest = before
        for _ in range(10):
            now = np.page.evaluate(size)
            widest = [max(a, b) for a, b in zip(widest, now)]
            np.page.wait_for_timeout(60)
        np.page.wait_for_function(SETTLED_JS, timeout=5000)
        assert widest == before, (before, widest)
    finally:
        np.close()


# --- מעל פתק שנפתח מעל עמוד --------------------------------------------------------------------------------------

#: עוצר את שלוש האנימציות של הטיפה פריים לפני הנחיתה, ומחזיר את נקודת הנחיתה ואת הצבע של הטיפה שם.
LAND_AND_HOLD_JS = """() => { const dab = document.querySelector('.sticky-note-throw-dab');
  const path = dab.querySelector('path'), shade = document.querySelector('.sticky-note-throw-shade');
  const flick = dab.getAnimations()[0], end = flick.effect.getTiming().duration - 1;
  [flick, ...path.getAnimations(), ...(shade ? shade.getAnimations() : [])]
    .forEach((a) => { a.pause(); a.currentTime = end; });
  const at = /translate\\(([-\\d.e]+)px, ([-\\d.e]+)px\\)/.exec(flick.effect.getKeyframes().at(-1).transform);
  return { x: Number(at[1]), y: Number(at[2]), fill: getComputedStyle(path).fill }; }"""


def drop_is_on_top(page):
    """הטיפה מצוירת מעל כל מה שבנקודת הנחיתה — הפתק שנפתח מעל עמוד והרקע המעומעם שלו: הפיקסל שם הוא הצבע של הטיפה.
    מחזיר את מה שנמדד, ו-``ok``. ``page.evaluate`` ולא ``wait_for_function``, שה-CSP של העמודים חוסם
    (``unsafe-eval``)."""
    hold = page.evaluate(LAND_AND_HOLD_JS)
    page.wait_for_timeout(50)
    fill = tuple(int(v) for v in hold["fill"][hold["fill"].index("(") + 1:hold["fill"].index(")")].split(","))
    seen = _pixel(page, hold["x"], hold["y"])
    return {"ok": all(abs(a - b) <= 3 for a, b in zip(seen, fill)), "seen": seen, "fill": fill}


# --- הפינות של פתק שאינו חותך ------------------------------------------------------------------------------------

THREADED = note("n1", "גוף", w=360, h=300, x=60, y=90, color=OLD,
                threads=[{"id": "t1", "number": 1, "status": "open", "comment_count": 2}])
#: הפינה השמאלית התחתונה של הפתק: נקודה שמחוץ לקשת של הפינה (``--note-radius``) ובתוך המלבן שלו.
CORNER_JS = """() => { const r = document.querySelector('.sticky-note[data-note-id="n1"]').getBoundingClientRect();
  return [r.left + 2, r.bottom - 3]; }"""
SQUARE_CANVAS = {"css/sticky-notes.css": [(
    "  border-radius: calc(var(--note-radius) - 1px);\n  pointer-events: none;\n}", "  pointer-events: none;\n}")]}


@pytest.mark.parametrize("rounded", [True, False], ids=["the-code", "control-square-canvas"])
def test_a_note_that_does_not_clip_keeps_the_old_paper_inside_its_rounded_corners(browser, rounded):  # noqa: F811
    """פתק עם בועת שרשור אינו חותך (``.is-unclipped``), והקנבס, ילד ישיר שלו, נחתך רק לתיבה של עצמו. הקנבס מעוגל
    ברדיוס הפנימי של הפתק, ולכן הצבע הישן אינו יוצא מהפינות. בריצת הבקרה הקנבס מרובע, והפינה צבועה בצהוב הישן."""
    np = DeletePage(browser, [THREADED], mutations={} if rounded else SQUARE_CANVAS)
    try:
        assert np.page.evaluate("() => document.querySelector('.sticky-note[data-note-id=\"n1\"]')"
                                ".classList.contains('is-unclipped')"), "בקרה: הפתק עם הבועות אינו חותך"
        corner = np.page.evaluate(CORNER_JS)
        page_bg = _pixel(np.page, *corner)
        _pick(np, NEW)
        np.page.evaluate(HOLD_JS)
        during = _pixel(np.page, *corner)
        assert (during == page_bg) is rounded, (during, page_bg)
        assert (during == _rgb(OLD)) is not rounded, during
    finally:
        np.close()
