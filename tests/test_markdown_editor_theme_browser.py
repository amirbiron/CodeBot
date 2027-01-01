"""שתי הערכות של העורך הציבורי (``/markdown-editor``) בדפדפן אמיתי: מי נבחרת בכניסה, הכפתור שמחליף, ומה מתחלף איתה.

**למה בדפדפן.** השרת שולח את שתי הערכות ולא יודע מי תוצג (``tests/test_markdown_editor_page.py`` בודק מה הוא שולח). הבחירה
נשענת על ``prefers-color-scheme``, על ``localStorage`` ועל אירוע ``storage`` מטאב אחר, והתנועה על View Transitions.

**ריצות הבקרה.** שלושה דברים כאן נראים תקינים גם כשהם שבורים, ולכן לכל אחד יש ריצה על אותו עמוד בלי ההגנה שלו, והיא חייבת
להראות את התקלה: הכלל ``data-theme-switching`` (בלעדיו המכחול חושף את הצבע הישן), והסימון ``data-page-theme-mode`` שמי שמסנכרן
את הערכה של האתר מכבד — פעם ב-``dark-mode.js`` ופעם בסנכרון בין טאבים. הקוד שיורד מהעמוד מוחלף בתשובה עצמה (``rewrite``), ולא
בקובץ.

העמוד מוגש כמו ב-``tests/test_markdown_editor_browser.py`` (``Session``), עם הערכות של ``tests/_editor_themes.py``. מדולג כשאין
Chromium.
"""

from __future__ import annotations

import io
import json

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from PIL import Image  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from _browser_harness import poll  # noqa: E402
from _editor_themes import DARK_THEME, LIGHT_THEME, editor_theme_store, fake_editor_theme  # noqa: E402
from test_markdown_editor_browser import DRAFT_KEY, URL, Session  # noqa: E402

KEY = "markdownEditorTheme.v1"
BUTTON = "[data-md-editor-theme]"
THEMES = {"dark": DARK_THEME, "light": LIGHT_THEME}
OTHER = {"dark": "light", "light": "dark"}

DOCUMENT = """# ערכות

::: details קיפול
תוכן מקופל
:::

```mermaid
flowchart LR
    A[התחלה] --> B[סוף]
```

```python
name = "x"
print(f"hello {name}")
```

""" + "פסקה שממלאת את העמוד.\n\n" * 60

#: מה העמוד מציג עכשיו. ``editorDark`` — האם CodeMirror בערכה כהה (``oneDark``), לפי ה-facet שלו ולא לפי צבע.
STATE = """() => {
  const root = document.documentElement, view = window.editorManager && window.editorManager.cmInstance;
  return {
    mode: root.dataset.pageThemeMode, theme: root.dataset.theme,
    paper: getComputedStyle(root).getPropertyValue('--bg-primary').trim(),
    heading: view ? getComputedStyle(document.querySelector('.cm-line .tok-heading')).color : null,
    editorDark: view ? view.state.facet(window.CodeMirror6.EditorView.darkTheme) : null,
    saved: localStorage.getItem('%s'),
  };
}""" % KEY

#: ההחלפה נגמרה: אין ``data-theme-switching``, אין View Transition שרצה, ואין מעבר צבע באמצע.
SETTLED = """() => !document.documentElement.hasAttribute('data-theme-switching')
  && (window.__transitions || []).every((t) => t.done)
  && !document.getAnimations().some((a) => a instanceof CSSTransition && a.playState === 'running')"""

#: נרשם לפני הסקריפטים של העמוד: כל View Transition, וכל אנימציה על השכבה החדשה. ``__holdPaint`` — החלק מהמכחול שבו הכול נעצר, כדי
#: לצלם: המכחול, וגם מעברי הצבע שרצים באותו רגע. השכבה החדשה היא תמונה חיה של העמוד, ובלי לעצור גם אותם הם היו נגמרים לפני הצילום.
RECORD_MOTION = """
window.__transitions = []; window.__paints = [];
if (document.startViewTransition) {
  const start = document.startViewTransition.bind(document);
  document.startViewTransition = (update) => {
    const transition = start(update), entry = {done: false};
    window.__transitions.push(entry);
    transition.finished.finally(() => { entry.done = true; });
    return transition;
  };
}
const animate = Element.prototype.animate;
Element.prototype.animate = function (frames, options) {
  const animation = animate.call(this, frames, options);
  if (options && options.pseudoElement === '::view-transition-new(root)') {
    window.__paints.push(options);
    if (window.__holdPaint) {
      const at = options.duration * window.__holdPaint;
      const fades = document.getAnimations().filter((a) => a instanceof CSSTransition);
      [animation, ...fades].forEach((a) => { a.pause(); a.currentTime = at; });
      window.__held = {paint: animation, fades};
    }
  }
  return animation;
};
"""


def rgb(hex_colour: str) -> str:
    return "rgb(%d, %d, %d)" % tuple(int(hex_colour[i : i + 2], 16) for i in (1, 3, 5))


def shown_as(mode: str, *, saved: str | None) -> dict:
    """המצב של ``STATE`` כשהעמוד כולו בערכה ``mode``: המשתנים, צבעי התחביר, הערכה של CodeMirror והסימון על ``<html>``."""
    theme = THEMES[mode]
    return {
        "mode": mode,
        "theme": f"shared:{theme['id']}",
        "paper": theme["colors"]["--bg-primary"],
        "heading": rgb(theme["syntax_colors"]["heading"]),
        "editorDark": mode == "dark",
        "saved": saved,
    }


@pytest.fixture(scope="module")
def browser(chromium_executable):
    import webapp.app as wa

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(wa, "_get_shared_theme_cached", fake_editor_theme)
        with sync_playwright() as pw:
            try:
                b = pw.chromium.launch(**({"executable_path": chromium_executable} if chromium_executable else {}))
            except Exception as exc:  # כשל חולף בהרמה, אחרי שהשער כבר אמר שיש דפדפן
                pytest.skip(f"Chromium לא עלה: {exc}")
            try:
                yield b, wa.app.test_client()
            finally:
                b.close()


@pytest.fixture
def visit(browser):
    """פותח את העמוד בהקשר דפדפן חדש. ``stored`` — מה שכבר באחסון של הדפדפן; ``init`` — סקריפטים שרצים לפני העמוד."""
    sessions = []

    def make(*, device="dark", stored=None, text=DOCUMENT, init=(), wait_preview=True, **kwargs):
        s = Session(*browser, color_scheme=device, **kwargs)
        sessions.append(s)
        items = {DRAFT_KEY: json.dumps({"code": text, "savedAt": 1}), **(stored or {})}
        # רק בכניסה הראשונה: רענון חייב לראות מה שהעמוד עצמו שמר
        s.ctx.add_init_script(
            "try { if (!sessionStorage.getItem('__seeded')) { sessionStorage.setItem('__seeded', '1');"
            f" for (const [k, v] of Object.entries({json.dumps(items)})) localStorage.setItem(k, v); }} }} catch (_) {{}}"
        )
        s.ctx.add_init_script(RECORD_MOTION)
        for script in init:
            s.ctx.add_init_script(script)
        s.open(wait_preview=wait_preview)
        return s

    yield make
    errors = [e for s in sessions for e in s.errors]
    for s in sessions:
        s.close()
    assert errors == []


def switch(page) -> None:
    page.click(BUTTON)
    poll(page, SETTLED, "ההחלפה נגמרה")


def without(path_end: str, old: str, new: str = ""):
    """``rewrite`` לריצת בקרה: מחליף קטע בתשובה אחת, ומוודא שהוא היה שם — אחרת הבקרה הייתה רצה על העמוד השלם."""
    done = []

    def rewrite(path: str, text: str) -> str:
        if not path.endswith(path_end):
            return text
        assert text.count(old) == 1, f"{path}: הקטע של ריצת הבקרה מופיע {text.count(old)} פעמים"
        done.append(path)
        return text.replace(old, new)

    rewrite.done = done
    return rewrite


# ---------------------------------------------------------------------------
# מי נבחרת
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("device", ["dark", "light"])
def test_the_first_visit_follows_the_device(visit, device):
    s = visit(device=device)

    assert s.page.evaluate(STATE) == shown_as(device, saved=None)
    # הכפתור אומר מה הלחיצה תעשה, גם לקורא מסך
    assert s.page.get_by_role("button", name={"dark": "מעבר לערכה בהירה", "light": "מעבר לערכה כהה"}[device]).count() == 1


@pytest.mark.parametrize("device", ["dark", "light"])
def test_a_click_switches_the_whole_page_and_is_remembered(visit, device):
    s = visit(device=device)
    other = OTHER[device]

    switch(s.page)
    assert s.page.evaluate(STATE) == shown_as(other, saved=other)
    assert s.editor_text() == DOCUMENT, "הטקסט שבעורך השתנה"

    s.reload()
    assert s.page.evaluate(STATE) == shown_as(other, saved=other), "הבחירה לא נשמרה לביקור הבא"


def test_a_click_back_forgets_the_choice_and_the_page_follows_the_device_again(visit):
    """הבחירה נשמרת רק כשהיא שונה ממה שהמכשיר מציג. כל עוד היא שמורה, שינוי של המכשיר לא נוגע בעמוד; לחיצה שמחזירה למצב של
    המכשיר מוחקת אותה, והעמוד הפתוח חוזר לעקוב אחריו."""
    s = visit(device="dark")
    switch(s.page)
    s.page.emulate_media(color_scheme="light")
    s.page.emulate_media(color_scheme="dark")
    assert s.page.evaluate(STATE) == shown_as("light", saved="light"), "המכשיר דרס בחירה של הגולש"

    switch(s.page)
    assert s.page.evaluate(STATE) == shown_as("dark", saved=None)

    paints = s.page.evaluate("() => window.__paints.length")
    s.page.emulate_media(color_scheme="light")
    poll(s.page, SETTLED, "ההחלפה נגמרה")
    assert s.page.evaluate(STATE) == shown_as("light", saved=None)
    assert s.page.evaluate("() => window.__paints.length") == paints, "המכחול שייך ללחיצה, ולא לשינוי של המכשיר"


def test_a_choice_in_one_tab_reaches_the_other_without_motion(visit):
    s = visit(device="dark")
    second = s.ctx.new_page()
    second.goto(URL)
    second.wait_for_selector(".cm-editor", timeout=30000)
    poll(second, "() => !window.editorManager.isLoading", "העורך בטאב השני עלה")

    switch(s.page)

    poll(second, "() => document.documentElement.dataset.pageThemeMode === 'light'", "הטאב השני עבר לערכה שנבחרה")
    poll(second, SETTLED, "ההחלפה נגמרה")
    assert second.evaluate(STATE) == shown_as("light", saved="light")
    assert second.evaluate("() => window.__paints.length") == 0


def test_with_storage_blocked_the_button_still_works(visit):
    s = visit(
        device="dark",
        init=["for (const m of ['getItem', 'setItem', 'removeItem']) Storage.prototype[m] = () => { throw new DOMException('blocked', 'SecurityError'); };"],
        text="",
    )
    mode = "() => document.documentElement.dataset.pageThemeMode"
    assert s.page.evaluate(mode) == "dark"
    switch(s.page)
    assert s.page.evaluate(mode) == "light"
    switch(s.page)
    assert s.page.evaluate(mode) == "dark"


# ---------------------------------------------------------------------------
# הערכה של האתר
# ---------------------------------------------------------------------------

#: מה מי שבחר פעם "כהה" או "בהיר" באתר נשאר איתו בדפדפן, והערכה שהאתר מציב לפיו.
SITE_PREFERENCES = [("dark", "dark"), ("light", "classic")]
OWNER_CHECK = "return document.documentElement.hasAttribute('data-page-theme-mode');"


@pytest.mark.parametrize(("preference", "_site_theme"), SITE_PREFERENCES)
@pytest.mark.parametrize("themes", ["both", "only-light"])
def test_an_old_site_preference_does_not_replace_the_theme_of_the_page(visit, monkeypatch, preference, _site_theme, themes):
    if themes == "only-light":
        import webapp.app as wa

        monkeypatch.setattr(wa, "_get_shared_theme_cached", editor_theme_store(LIGHT_THEME))
    s = visit(device="light", stored={"dark_mode_preference": preference})

    assert s.page.evaluate(STATE) == shown_as("light", saved=None)
    assert s.page.locator(BUTTON).count() == (1 if themes == "both" else 0)


@pytest.mark.parametrize(("preference", "site_theme"), SITE_PREFERENCES)
def test_control_without_the_guard_the_site_preference_takes_over(visit, preference, site_theme):
    rewrite = without("/js/dark-mode.js", OWNER_CHECK, "return false;")
    s = visit(device="light", stored={"dark_mode_preference": preference}, rewrite=rewrite)

    assert rewrite.done and s.page.evaluate(STATE)["theme"] == site_theme


@pytest.mark.parametrize("guarded", [True, False], ids=["guarded", "control-without-the-guard"])
def test_a_site_theme_saved_in_another_tab_does_not_reach_this_page(visit, guarded):
    """סנכרון הערכה בין טאבים (``initThemeCrossTabSync``) כותב ``data-theme`` בעצמו, ולכן יש לו הגנה משלו."""
    guard = "if (htmlEl.hasAttribute('data-page-theme-mode')) { return; }"
    s = visit(device="dark", rewrite=None if guarded else without("/markdown-editor", guard))
    writer = s.ctx.new_page()
    writer.goto(URL.replace("/markdown-editor", "/privacy"))
    # הכתיבה השנייה מסמנת שהראשונה כבר טופלה: אירועי ``storage`` מגיעים לפי הסדר
    s.page.evaluate("() => window.addEventListener('storage', (e) => { if (e.key === '__done') window.__done = true; })")

    writer.evaluate("() => { localStorage.setItem('user_theme', 'nebula'); localStorage.setItem('__done', '1'); }")
    poll(s.page, "() => window.__done === true", "האירוע מהטאב השני הגיע")

    expected = f"shared:{DARK_THEME['id']}" if guarded else "nebula"
    assert s.page.evaluate(STATE)["theme"] == expected


# ---------------------------------------------------------------------------
# מה מתחלף
# ---------------------------------------------------------------------------

#: הצבעים של כל אלמנט בעמוד. בלי מה שבתוך התרשימים: יש להם בדיקה משלהם.
COLOURS = """() => [...document.querySelectorAll('html, body, body *')]
  .filter((el) => !el.closest('svg, script, style, template') && !el.closest('.cm-cursorLayer'))
  .map((el) => { const s = getComputedStyle(el);
    return [el.tagName + '.' + (el.getAttribute('class') || ''), s.color, s.backgroundColor, s.backgroundImage, s.borderTopColor, s.boxShadow].join(' | '); })"""


def test_switching_gives_the_same_colours_as_arriving_in_that_theme(visit):
    """אם משהו נשאר מהערכה הקודמת — משתנה, כלל תחביר, ערכה של CodeMirror, או מעבר שנעצר — הוא שונה ממי שנכנס ישר לערכה הזו."""
    def colours(s):
        poll(s.page, "() => !!document.querySelector('.mermaid-diagram svg')", "התרשים צויר")
        poll(s.page, SETTLED, "ההחלפה נגמרה")
        s.page.mouse.move(2, 2)
        s.page.evaluate("() => document.activeElement && document.activeElement.blur()")
        poll(s.page, SETTLED, "אין מעבר צבע של ריחוף")
        return s.page.evaluate(COLOURS)

    arrived = {mode: colours(visit(device=mode)) for mode in THEMES}
    assert len(arrived["dark"]) > 300, "בקרה: נאספו מעט מדי אלמנטים"
    differ = sum(a != b for a, b in zip(arrived["dark"], arrived["light"]))
    assert differ > 100, "בקרה: שתי הערכות נותנות כמעט אותם צבעים, וההשוואה לא הייתה תופסת כלום"

    for mode in THEMES:
        s = visit(device=OTHER[mode])
        switch(s.page)
        switched = colours(s)
        wrong = [(a, b) for a, b in zip(arrived[mode], switched) if a != b]
        assert len(switched) == len(arrived[mode]) and wrong == [], wrong[:5]


@pytest.mark.parametrize("guarded", [True, False], ids=["guarded", "control-without-data-theme-switching"])
def test_while_the_brush_moves_the_new_layer_is_already_in_the_new_colour(visit, guarded):
    """``dark-mode.css`` שם מעבר של 0.3 שניות על כל אלמנט, והשכבה החדשה מצולמת ברגע ההחלפה. הכלל ``data-theme-switching`` מכבה
    אותו; בלעדיו המכחול חושף את הצבע הישן. נמדד בפיקסל, כי ה-computed style לא יודע מה צולם."""
    rewrite = None if guarded else without("/markdown-editor", "[data-theme-switching] *,\n[data-theme-switching] *::before,", "[data-none] *,")
    s = visit(device="dark", rewrite=rewrite)
    s.page.evaluate("() => { window.__holdPaint = 0.25; }")
    # הנייר של התצוגה החיה, שנמצא מתחת לכפתור והמכחול כבר עבר עליו, והפינה הרחוקה, שהוא עוד לא הגיע אליה. הנייר ולא רקע העמוד: רקע
    # העמוד הוא גרדיאנט, ומעבר הצבע לא חל עליו.
    spots = s.page.evaluate("""() => {
      const paper = document.querySelector('[data-preview-canvas]').getBoundingClientRect();
      return {near: [paper.left + 8, paper.top + 8], far: [innerWidth - 6, innerHeight - 6]};
    }""")
    before = _pixels(s.page, spots)
    s.page.click(BUTTON)
    poll(s.page, "() => !!window.__held", "המכחול התחיל")
    during = _pixels(s.page, spots)
    fades = s.page.evaluate("() => window.__held.fades.length")
    s.page.evaluate("() => { [window.__held.paint, ...window.__held.fades].forEach((a) => a.finish()); }")
    poll(s.page, SETTLED, "ההחלפה נגמרה")
    after = _pixels(s.page, spots)

    assert _far_apart(before["near"], after["near"]), "בקרה: שתי הערכות נראות אותו דבר בנקודה הזו"
    assert not _far_apart(during["far"], before["far"]), "המכחול הגיע לפינה הרחוקה כבר ברבע הדרך"
    assert (fades == 0) is guarded, fades
    assert _far_apart(during["near"], after["near"]) is (not guarded), (before, during, after)


def _pixels(page, spots: dict) -> dict:
    shot = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
    return {name: shot.getpixel((int(x), int(y))) for name, (x, y) in spots.items()}


def _far_apart(a, b, limit: int = 12) -> bool:
    return any(abs(x - y) > limit for x, y in zip(a, b))


def test_drawn_diagrams_change_and_nothing_else_moves(visit):
    """התרשימים מצוירים מחדש במקומם: רינדור של התצוגה כולה היה סוגר את הקיפול ומחליף את האלמנטים."""
    s = visit(device="dark")
    page = s.page
    poll(page, "() => !!document.querySelector('.mermaid-diagram svg')", "התרשים צויר")
    page.evaluate("""() => {
      const canvas = document.querySelector('[data-preview-canvas]');
      canvas.querySelector('details').open = true;
      window.__holder = canvas.querySelector('.mermaid-diagram');
      window.__svg = window.__holder.querySelector('svg');
    }""")
    box = page.locator("[data-preview-canvas]").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 200)
    page.mouse.wheel(0, 150)
    page.wait_for_timeout(400)  # הגלילה המסונכרנת מזיזה את העורך לפני שמודדים
    look = """() => {
      const canvas = document.querySelector('[data-preview-canvas]'), svg = window.__holder.querySelector('svg');
      return {open: canvas.querySelector('details').open, scroll: canvas.scrollTop, height: Math.round(window.__holder.getBoundingClientRect().height),
              editor: window.editorManager.cmInstance.scrollDOM.scrollTop, inPage: window.__holder.isConnected,
              arrow: getComputedStyle(svg.querySelector('.arrowMarkerPath') || svg.querySelector('marker path')).fill};
    }"""
    before = page.evaluate(look)
    assert before["open"] and before["scroll"] > 0, before

    switch(page)
    poll(page, "() => window.__holder.querySelector('svg') && window.__holder.querySelector('svg') !== window.__svg", "התרשים צויר מחדש")
    after = page.evaluate(look)

    assert after["arrow"] != before["arrow"], "התרשים צויר שוב באותה ערכה"
    assert {**after, "arrow": None} == {**before, "arrow": None}


def test_with_reduced_motion_the_theme_switches_at_once(visit):
    s = visit(device="dark", reduced_motion="reduce")
    switch(s.page)

    assert s.page.evaluate(STATE) == shown_as("light", saved="light")
    assert s.page.evaluate("() => [window.__transitions.length, window.__paints.length]") == [0, 0]
    poll(s.page, "() => !!document.querySelector('.mermaid-diagram svg')", "גם בלי תנועה התרשים מצויר")


def test_with_motion_one_brush_runs_in_the_shared_timing(visit):
    """בקרה לבדיקה שמעל: עם תנועה יש בדיוק מכחול אחד, בתזמון ``MOTION.themePaint``."""
    s = visit(device="dark")
    switch(s.page)

    assert s.page.evaluate("""() => {
      const t = window.AnimUtils.MOTION.themePaint;
      return window.__transitions.length === 1 && window.__paints.length === 1
        && window.__paints[0].duration === t.duration && window.__paints[0].easing === t.easing;
    }""")


def test_without_view_transitions_the_theme_switches_at_once(visit):
    s = visit(device="dark", init=["document.startViewTransition = undefined;"])
    switch(s.page)

    assert s.page.evaluate(STATE) == shown_as("light", saved="light")
    assert s.page.evaluate("() => window.__paints.length") == 0


def test_a_click_before_the_editor_is_up_reaches_it(browser):
    """אפשר ללחוץ בזמן "טוען עורך...": העורך נבנה בערכה שהעמוד עלה בה, ומתיישר כשהוא עולה. והכיתוב עצמו בצבע הטקסט של הערכה."""
    s = Session(*browser, color_scheme="dark")
    held = []
    try:
        s.ctx.add_init_script(RECORD_MOTION)
        s.page.route("**/codemirror.local.js*", lambda route: held.append(route))
        s.page.goto(URL, wait_until="commit")
        s.page.wait_for_selector(".editor-loading", timeout=30000)
        poll(s.page, "() => !!window.MarkdownEditorPage && !!document.querySelector('.editor-loading')", "הסקריפטים של העמוד רצו")
        for _ in range(100):
            if held:
                break
            s.page.wait_for_timeout(50)
        assert held and s.page.evaluate("() => !window.editorManager.cmInstance"), "התנאי: העורך עוד נטען"

        switch(s.page)
        colour = s.page.evaluate("() => getComputedStyle(document.querySelector('.editor-loading')).color")
        assert colour == rgb(LIGHT_THEME["colors"]["--text-primary"])

        held[0].fallback()
        s.page.wait_for_selector(".cm-editor", timeout=30000)
        poll(s.page, "() => !window.editorManager.cmInstance.state.facet(window.CodeMirror6.EditorView.darkTheme)", "העורך עבר לערכה הבהירה")
        assert s.page.evaluate(STATE) == shown_as("light", saved="light")
        assert s.errors == []
    finally:
        s.close()


@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_diagrams_follow_the_page_even_when_the_editor_did_not_switch(visit, motion):
    """העמוד כבר בצבע החדש, ולכן התרשימים מצוירים מחדש גם כשההחלפה של העורך נכשלה. והכשל עצמו עולה, ולא נבלע."""
    s = visit(device="dark", reduced_motion=motion)
    page = s.page
    poll(page, "() => !!document.querySelector('.mermaid-diagram svg')", "התרשים צויר")
    page.evaluate("""() => {
      window.__svg = document.querySelector('.mermaid-diagram svg');
      window.editorManager.updateTheme = () => Promise.reject(new Error('editor theme failed'));
    }""")
    page.click(BUTTON)
    poll(page, "() => { const svg = document.querySelector('.mermaid-diagram svg'); return !!svg && svg !== window.__svg; }", "התרשים צויר מחדש")

    assert page.evaluate("() => document.documentElement.dataset.pageThemeMode") == "light"
    assert s.errors and all("editor theme failed" in e for e in s.errors), s.errors
    s.errors.clear()


def test_a_render_in_the_middle_of_a_redraw_does_not_wait_for_the_old_diagrams(visit):
    """הקלדה בזמן שהתרשימים מצוירים בערכה החדשה מחליפה את התוכן, והמקומות הישנים מתנתקים. הציור שלהם נעצר: נגמר רק התרשים שכבר
    התחיל, ואחריו באים החדשים. בלי זה הם היו מחכים לכל הישנים."""
    text = "".join(f"```mermaid\nflowchart LR\n    A{i} --> B{i}\n```\n\n" for i in range(4))
    s = visit(device="dark", reduced_motion="reduce", text=text)
    page = s.page
    poll(page, "() => document.querySelectorAll('.mermaid-diagram svg').length === 4", "כל התרשימים צוירו")
    page.evaluate("""() => {
      window.__drawn = 0;
      const render = window.mermaid.render.bind(window.mermaid);
      window.mermaid.render = async (...args) => { window.__drawn += 1; await new Promise((r) => setTimeout(r, 400)); return render(...args); };
    }""")
    page.click(BUTTON)
    poll(page, "() => window.__drawn === 1", "הציור מחדש התחיל")
    page.evaluate("""() => {
      const preview = window.livePreviewController;
      preview.state.lastRenderedHash = null;
      preview.scheduleUpdate(true);
    }""")
    poll(page, "() => document.querySelectorAll('.mermaid-diagram svg').length === 4", "הרינדור החדש צייר את כל התרשימים")

    assert page.evaluate("() => window.__drawn") == 1 + 4


def test_a_slow_editor_theme_does_not_come_back_over_a_newer_one(visit):
    """כשהעורך נטען מה-CDN, הערכה הכהה שלו מגיעה מהרשת והבהירה מיד. שתי לחיצות מהירות — והכהה, שחזרה אחרונה, לא דורסת את הבהירה."""
    s = visit(device="light", reduced_motion="reduce")
    page = s.page
    page.evaluate("""() => {
      const api = window.CodeMirror6, theme = api.getTheme;
      api.getTheme = (name) => (name === 'dark' ? new Promise((resolve) => setTimeout(() => { resolve(theme(name)); window.__arrived = true; }, 500)) : theme(name));
    }""")
    page.click(BUTTON)
    page.click(BUTTON)
    poll(page, "() => window.__arrived === true", "הערכה הכהה הגיעה")
    poll(page, SETTLED, "ההחלפה נגמרה")

    assert page.evaluate(STATE) == shown_as("light", saved=None)


def test_a_choice_made_while_the_scripts_load_is_not_missed(browser):
    """טאב אחר החליף ערכה אחרי שהסקריפט ב-``head`` בחר ולפני ש-``editor-theme.js`` נרשם לאירוע: האירוע כבר עבר, והבחירה נקראת שוב."""
    s = Session(*browser, color_scheme="dark")
    held = []
    try:
        s.page.route("**/editor-theme.js*", lambda route: held.append(route))
        s.page.goto(URL, wait_until="commit")
        poll(s.page, "() => !!window.pageTheme", "הסקריפט ב-head רץ")
        for _ in range(200):
            if held:
                break
            s.page.wait_for_timeout(50)
        assert held and s.page.evaluate("() => document.documentElement.dataset.pageThemeMode") == "dark", "התנאי: העמוד עלה בכהה"
        # כתיבה מאותו טאב לא שולחת ``storage`` — בדיוק כמו אירוע שהגיע לפני שמישהו הקשיב
        s.page.evaluate("(key) => localStorage.setItem(key, 'light')", KEY)
        held[0].fallback()
        s.page.wait_for_selector(".cm-editor", timeout=30000)
        poll(s.page, "() => !window.editorManager.isLoading", "העורך עלה")
        poll(s.page, SETTLED, "ההחלפה נגמרה")
        assert s.page.evaluate(STATE) == shown_as("light", saved="light")
        assert s.errors == []
    finally:
        s.close()


# ---------------------------------------------------------------------------
# צבעים שהיו קבועים
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("site_theme", ["classic", "ocean", "rose-pine-dawn", "dark", "dim", "nebula", "high-contrast"])
def test_in_a_site_theme_the_alerts_menu_is_opaque_with_a_border(visit, monkeypatch, site_theme):
    """כששתי הערכות של העמוד חסרות הוא עולה בערכה של האתר. Dim ו-High Contrast לא מגדירות את כל הטוקנים, ותפריט שקוף היה מציג את
    הפריטים מעל הטקסט."""
    import webapp.app as wa

    monkeypatch.setattr(wa, "_get_shared_theme_cached", lambda theme_id: None)
    s = visit(text="# א")
    s.page.evaluate("(t) => { document.documentElement.setAttribute('data-theme', t); document.documentElement.removeAttribute('data-theme-type'); }", site_theme)
    poll(s.page, SETTLED, "מעבר הצבע נגמר")
    menu = s.page.evaluate("""() => {
      const c = getComputedStyle(document.querySelector('.md-toolbar-group--inline .md-toolbar-submenu'));
      const alpha = (v) => { const m = v.match(/[\\d.]+/g); return m.length > 3 ? Number(m[3]) : 1; };
      return {background: alpha(c.backgroundColor), border: c.borderTopStyle, width: c.borderTopWidth, line: alpha(c.borderTopColor)};
    }""")

    assert menu["background"] == 1, menu
    assert menu["border"] == "solid" and menu["width"] == "1px" and menu["line"] > 0, menu


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_the_alerts_menu_and_code_inside_a_string_take_the_theme_colours(visit, mode):
    s = visit(device=mode)
    poll(s.page, "() => !!document.querySelector('#md-content .hljs-subst')", "בלוק הקוד הודגש")
    seen = s.page.evaluate("""() => {
      const of = (sel) => getComputedStyle(document.querySelector(sel));
      const menu = of('.md-toolbar-group--inline .md-toolbar-submenu');
      return {menu: menu.backgroundColor, border: menu.borderTopColor, item: of('.md-toolbar-group--inline .md-toolbar-submenu .md-toolbar-item').color,
              subst: of('#md-content .hljs-subst').color, code: of('#md-content pre code.hljs').color};
    }""")
    colours = {name: rgb(value) for name, value in THEMES[mode]["colors"].items()}

    assert seen["menu"] == colours["--bg-secondary"] and seen["border"] == colours["--card-border"]
    assert seen["item"] == colours["--text-primary"]
    assert seen["subst"] == seen["code"] == colours["--text-primary"]


@pytest.mark.parametrize("width", [360, 390, 768, 820, 1280])
def test_the_round_button_stands_in_line_and_does_not_widen_the_page(visit, width):
    # בטלפון התצוגה לא מרונדרת עד שעוברים אליה
    s = visit(device="light", width=width, height=900, mobile=width < 768, text="# א", wait_preview=width >= 768)
    box = s.page.evaluate("""() => {
      const r = (e) => { const b = e.getBoundingClientRect(); return {x: b.x, y: b.y, w: b.width, h: b.height}; };
      const button = document.querySelector('%s');
      return {button: r(button), neighbour: r(button.previousElementSibling), radius: getComputedStyle(button).borderRadius,
              page: document.documentElement.scrollWidth - innerWidth};
    }""" % BUTTON)

    assert box["button"]["w"] == box["button"]["h"] >= 44 and box["radius"] == "50%"
    assert abs(box["button"]["h"] - box["neighbour"]["h"]) <= 1, "העיגול לא בגובה של הכפתורים שלידו"
    assert box["page"] <= 0, "העמוד נמתח לרוחב"
    assert box["button"]["x"] >= 0 and box["button"]["x"] + box["button"]["w"] <= width
