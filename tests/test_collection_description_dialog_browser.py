"""חלון התיאור בעמוד האוספים (ℹ️ בכרטיס) — בכרומיום, מול ה-CSS וה-JS האמיתיים.

**החלון** (``openDescriptionModal`` ב-``collections.js``) הוא משטח של הערכה: אותו משטח של חלון התזכורות בבועה
(``.notif-popover``), בבורר מקובץ ב-``base.html``. עד דצמבר 2026 הוא היה ``.collection-modal``: לבן קבוע בערכה מיובאת,
כשהכותרת והפסקה בצבעי הערכה (``dark-mode.css``), ולכן בערכה מיובאת כהה הטקסט כמעט לא נראה. כאן הוא נמדד בכל ערכה
מובנית ובארבע הערכות המיובאות שהמשתמש עובד בהן (``IMPORTED_THEMES``, כמו שהן שמורות בבדיקה של חלון המחיקה).

**התנועה** — ``MorphTooltip`` המשופר שהמשתמש מסר (``MOTION.desc*`` ב-``utils/animations.js``): הצורה צומחת מ-ℹ️ אל מרכז
המסך ומתכווצת בחזרה לתוכו, הטיפות נגררות אחריה בלי להתנתק, ולחיצה באמצע התנועה הופכת את הכיוון מהמקום שבו היא
נמצאת. הזמן נשלט כאן דרך ``document.getAnimations()``: כל ``transition`` של CSS הוא ``CSSTransition``, ואפשר לעצור אותו
ולהציב אותו בכל רגע.

לכל בדיקה מרכזית יש ריצת בקרה, על הקוד בלי החלק שהיא בודקת, שמוכיחה שהיא מסוגלת להיכשל. העמוד מורכב מה-CSS האמיתי
בסדר ש-``base.html`` טוען אותו — הבלוקים שלו, ``animations.css``, ``collections.css``, ``high-contrast.css`` ו-``dark-mode.css``
— ולערכה מיובאת המשתנים שלה ב-``:root[data-theme="custom"]``, כמו ``<style id="user-custom-theme">``.

מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``).
"""

from __future__ import annotations

import json
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from _css_rules import template_css  # noqa: E402
from test_sticky_note_delete_confirm_browser import (  # noqa: E402
    BASE_TEMPLATE, BUILTIN, IMPORTED_THEMES, _imported_vars, _theme_attrs,
)
from test_sticky_note_search_browser import MIME, STATIC_DIR, browser, playwright_instance  # noqa: E402,F401

THEMES = BUILTIN + tuple(IMPORTED_THEMES)
SHEETS = ("animations.css", "collections.css", "high-contrast.css", "dark-mode.css")
SCRIPTS = ("js/utils/file-name.js", "js/utils/animations.js", "js/collections.js")

FILE_NAME = "custom_themes_guide.md"
DESCRIPTION = "מדריך קצר להגדרת ערכות מיובאות: איך לייבא קובץ JSON של VS Code, ומה עושים כשצבע יוצא חלש."
COLLECTION = {"id": "c1", "name": "תיעוד", "icon": "📁", "color": "blue", "items_count": 1, "is_favorite": False}


def _api(description=DESCRIPTION):
    return {
        "/api/collections/c1/items": {"ok": True, "items": [{"source": "regular", "file_name": FILE_NAME, "id": "i1",
                                                            "description": description}],
                                      "total": 1, "page": 1, "per_page": 20},
        "/api/collections/c1": {"ok": True, "collection": COLLECTION},
        "/api/collections": {"ok": True, "collections": [COLLECTION]},
        "/api/collections/tags/metadata": {"ok": True, "tags": []},
    }


def _page_html(theme, base_css, api):
    sheets = "\n".join(f'<link rel="stylesheet" href="/static/css/{name}">' for name in SHEETS)
    custom = f"<style>{_imported_vars(theme)}</style>" if theme in IMPORTED_THEMES else ""
    scripts = "\n".join(f'<script src="/static/{s}"></script>' for s in SCRIPTS)
    return f"""<!doctype html>
<html dir="rtl" lang="he" {_theme_attrs(theme)}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>{base_css}</style>
{sheets}
{custom}
</head><body>
<div class="collections-layout" style="padding:16px">
  <aside class="collections-sidebar"><div id="collectionsSidebar"></div></aside>
  <section class="collections-content" id="collectionsContent" data-default-collection-id="c1" data-tags-enabled="0"
    data-tags-toolbar-enabled="0" data-open-file-url="/open"></section>
</div>
<script>
window.__API = {json.dumps(api, ensure_ascii=False)};
window.fetch = async (url) => {{
  const body = window.__API[new URL(url, location.href).pathname] || {{ ok: true }};
  return {{ ok: true, status: 200, json: async () => body, text: async () => JSON.stringify(body) }};
}};
</script>
{scripts}
</body></html>"""


class DescPage:
    """עמוד אוסף עם כרטיס אחד שיש לו תיאור. ``mutations`` — החלפות בקבצים שמוגשים, ו-``base_css`` — ה-CSS של
    ``base.html`` במקום האמיתי: לריצות הבקרה."""

    def __init__(self, browser, *, theme="dark", viewport=(1024, 1366), mutations=None, base_css=None,
                 reduced_motion=False, description=DESCRIPTION):
        self.mutations = mutations or {}
        self.html = _page_html(theme, template_css(BASE_TEMPLATE) if base_css is None else base_css,
                               _api(description))
        self.ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]},
                                       reduced_motion="reduce" if reduced_motion else "no-preference")
        # **כשל באתחול סוגר את ההקשר שכבר נפתח**, ומעלה את החריגה המקורית — אחרת ``close`` של הקורא אינו מגיע.
        try:
            self.page = self.ctx.new_page()
            self.errors: list[str] = []
            self.page.on("pageerror", lambda e: self.errors.append(str(e)))
            self.page.route("**/*", self._serve)
            self.page.goto("http://app.test/collections/c1")
            self.page.wait_for_selector(".collection-card .desc-info")
            # הכרטיס נכנס בתנועה משלו (``slideUpFade``); ℹ️ נמדד רק כשהוא במקומו.
            self.page.wait_for_function("() => document.getAnimations().every((a) => a.playState === 'finished')")
        except BaseException:
            self.ctx.close()
            raise

    def _serve(self, route):
        path = urlsplit(route.request.url).path
        if path.startswith("/collections/"):
            route.fulfill(status=200, content_type="text/html", body=self.html)
            return
        rel = path[len("/static/"):] if path.startswith("/static/") else ""
        target = (STATIC_DIR / rel).resolve()
        if not rel or not target.is_file() or STATIC_DIR.resolve() not in target.parents:
            route.fulfill(status=404, body="")
            return
        body = target.read_text(encoding="utf-8")
        for old, new in self.mutations.get(rel, ()):
            assert body.count(old) == 1, f"בקרה: הקטע להחלפה לא נמצא פעם אחת ב-{rel}: {old[:60]!r}"
            body = body.replace(old, new)
        route.fulfill(status=200, content_type=MIME.get(target.suffix, "text/plain"), body=body)

    def open(self):
        """לחיצה על ℹ️ — ב-``click()`` של ה-DOM, בלי עכבר: ריחוף מגדיל את ℹ️ (``.desc-info:hover``), ובטאבלט אין ריחוף —
        וההמתנה לחלון פתוח."""
        self.page.evaluate("() => document.querySelector('.collection-card .desc-info').click()")
        self.page.wait_for_selector("dialog.desc-dialog[open] .desc-dialog-card")

    def settle(self):
        """כל התנועות בעמוד הגיעו לסוף."""
        self.page.wait_for_function("() => document.getAnimations().every((a) => a.playState === 'finished')")

    def freeze_at(self, ms):
        """עוצר את התנועות של החלון ומציב אותן ב-``ms`` מתחילתן. רק ``CSSTransition``: כך החלון זז, ותנועות אחרות בעמוד
        (הכניסה של הכרטיס, ``animation`` של CSS) לא חוזרות להתחלה."""
        self.page.evaluate("""(t) => document.getAnimations().filter((a) => a instanceof CSSTransition)
            .forEach((a) => { a.pause(); a.currentTime = t; })""", ms)

    def close(self):
        self.ctx.close()


def _desc_page(browser, **opts):
    return DescPage(browser, **opts)


# --- הצבעים: החלון הוא משטח של הערכה --------------------------------------------------------------------------

#: הצבעים בחלון כמו שהם מצוירים, ויחסי הניגודיות של כל טקסט בו מול מה שמתחתיו (WCAG 2.1). אותה שיטה של
#: ``COLOURS_JS`` בבדיקה של חלון המחיקה: הצבעים מורכבים על קנבס, כי חלקם חצי-שקופים. ``surface`` — הכרטיס של הערכה על
#: הרקע שלה, מהטוקנים של השורש: מה שהחלון אמור להיות.
COLOURS_JS = """() => {
  const card = document.querySelector('dialog.desc-dialog .desc-dialog-card');
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const ctx = cv.getContext('2d', { willReadFrequently: true });
  const over = (paint, under) => {
    ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = under; ctx.fillRect(0, 0, 1, 1);
    if (paint) { ctx.fillStyle = paint; ctx.fillRect(0, 0, 1, 1); }
    const d = ctx.getImageData(0, 0, 1, 1).data; return `rgb(${d[0]}, ${d[1]}, ${d[2]})`;
  };
  const lum = (c) => { const m = c.match(/\\d+/g).map(Number).slice(0, 3).map((v) => { v /= 255;
    return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2]; };
  const ratio = (a, b) => { const x = lum(a), y = lum(b);
    return Math.round(((Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)) * 100) / 100; };
  const cs = (e) => getComputedStyle(e);
  const layer = (el, under) => { let bg = over(cs(el).backgroundColor, under);
    const g = cs(el).backgroundImage.match(/linear-gradient\\((rgba?\\([^)]*\\)|color\\([^)]*\\))/);
    return g ? over(g[1], bg) : bg; };
  const root = cs(document.documentElement);
  const surface = over(root.getPropertyValue('--card-bg').trim(),
                       over(root.getPropertyValue('--bg-primary').trim(), 'rgb(128, 128, 128)'));
  const bg = layer(card, 'rgb(128, 128, 128)');
  const row = card.querySelector('.desc-dialog-file'); const rowBg = layer(row, bg);
  const text = (el, under) => ratio(over(cs(el).color, under), under);
  const btn = card.querySelector('.desc-dialog-actions .btn'); const btnBg = layer(btn, bg);
  return {
    bg, surface, rowBg, luminance: Math.round(lum(bg) * 100) / 100,
    title: text(card.querySelector('.desc-dialog-title-text'), bg),
    text: text(card.querySelector('.desc-dialog-text'), bg),
    name: text(card.querySelector('.desc-dialog-name'), rowBg),
    close: ratio(over(cs(btn).color, btnBg), btnBg),
    nameColour: cs(card.querySelector('.desc-dialog-name')).color,
    titleColour: cs(card.querySelector('.desc-dialog-title-text')).color,
    paragraphs: card.querySelectorAll('p').length,
  };
}"""


def _colours(browser, theme, **opts):
    dp = _desc_page(browser, theme=theme, **opts)
    try:
        dp.open()
        dp.settle()
        assert not dp.errors, dp.errors
        return dp.page.evaluate(COLOURS_JS)
    finally:
        dp.close()


@pytest.mark.parametrize("theme", THEMES)
def test_the_description_window_takes_the_theme_colours(browser, theme):
    """החלון הוא הכרטיס של הערכה — בכל ערכה מובנית ובארבע הערכות המיובאות — וכל טקסט בו קריא: הכותרת, התיאור, שם
    הקובץ ו"סגור", 4.5:1 לפחות מול מה שמצויר מתחתם. Classic — שמנת בהירה, כמו חלון התזכורות; ניגודיות גבוהה — שחור."""
    c = _colours(browser, theme)
    if theme == "classic":
        assert c["luminance"] >= 0.8, c
    elif theme == "high-contrast":
        assert c["bg"] == "rgb(0, 0, 0)", c
    else:
        assert c["bg"] == c["surface"], c
    if theme != "high-contrast":
        assert c["rowBg"] != c["bg"], c
    assert c["paragraphs"] == 0, c
    low = {k: c[k] for k in ("title", "text", "name", "close") if c[k] < 4.5}
    assert not low, (low, c)


SURFACE_GROUP = "        .desc-dialog-card,\n        .sticky-confirm-card,\n        .notif-popover {"


def test_without_the_shared_surface_the_window_is_not_the_theme_card(browser):
    """ריצת בקרה: בלי ``.desc-dialog-card`` בבורר המקובץ של ``base.html``, הכרטיס אינו המשטח של הערכה."""
    base = template_css(BASE_TEMPLATE)
    assert base.count(SURFACE_GROUP) == 1, "בקרה: הבורר המקובץ נמצא"
    c = _colours(browser, "morass", base_css=base.replace(SURFACE_GROUP, "        .sticky-confirm-card,\n        .notif-popover {"))
    assert c["bg"] != c["surface"], c


def test_the_file_name_takes_the_theme_file_name_colour(browser):
    """שם הקובץ נושא ``file-name-text``: ערכה שמצהירה על ``--file-name-color-override`` צובעת אותו כמו בעמוד הקבצים
    (morassV4: ``#dcdcaa``), וערכה שאינה מצהירה — בצבע הטקסט שלה, כמו הכותרת (Cobalt Next)."""
    assert IMPORTED_THEMES["morass"]["variables"]["--file-name-color-override"] == "#dcdcaa"
    assert "--file-name-color-override" not in IMPORTED_THEMES["cobalt"].get("variables", {})
    morass = _colours(browser, "morass")
    assert morass["nameColour"] == "rgb(220, 220, 170)", morass
    cobalt = _colours(browser, "cobalt")
    assert cobalt["nameColour"] == cobalt["titleColour"], cobalt


def test_without_the_hook_class_the_name_is_not_the_file_name_colour(browser):
    """ריצת בקרה: בלי ``file-name-text`` על השם, morassV4 צובעת אותו בצבע הטקסט ולא ב-``#dcdcaa``."""
    c = _colours(browser, "morass", mutations={"js/collections.js": [
        ("descEl('span', 'desc-dialog-name file-name-text')", "descEl('span', 'desc-dialog-name')")]})
    assert c["nameColour"] != "rgb(220, 220, 170)", c


# --- "סגור" משמאל -------------------------------------------------------------------------------------------------

CLOSE_GAPS_JS = """() => { const c = document.querySelector('dialog.desc-dialog .desc-dialog-card').getBoundingClientRect();
  const b = document.querySelector('dialog.desc-dialog .desc-dialog-actions .btn').getBoundingClientRect();
  return { left: b.left - c.left, right: c.right - b.right }; }"""

ACTIONS_GROUP = "        .desc-dialog-actions,\n        .sticky-confirm-actions,\n        .notif-popover__actions { display: flex;"


def _close_gaps(browser, **opts):
    dp = _desc_page(browser, **opts)
    try:
        dp.open()
        dp.settle()
        return dp.page.evaluate(CLOSE_GAPS_JS)
    finally:
        dp.close()


def test_close_sits_at_the_left_edge(browser):
    """"סגור" בקצה השמאלי של שורת הכפתורים, כמו בחלון התזכורות (הכרעת המשתמש)."""
    g = _close_gaps(browser)
    assert g["left"] < 20 < g["right"], g


def test_without_the_actions_group_close_sits_at_the_right(browser):
    """ריצת בקרה: בלי ``.desc-dialog-actions`` בבורר שנותן ``justify-content: flex-end``, "סגור" יושב מימין."""
    base = template_css(BASE_TEMPLATE)
    assert base.count(ACTIONS_GROUP) == 1, "בקרה: הבורר נמצא"
    g = _close_gaps(browser, base_css=base.replace(ACTIONS_GROUP, ACTIONS_GROUP.replace("        .desc-dialog-actions,\n", "")))
    assert g["right"] < 20 < g["left"], g


# --- התנועה ------------------------------------------------------------------------------------------------------

BOXES_JS = """() => {
  const box = (sel) => { const el = document.querySelector(sel); if (!el) return null;
    const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; };
  return { info: box('.collection-card .desc-info'), body: box('.desc-morph-body'),
    card: box('dialog.desc-dialog .desc-dialog-card'), clone: box('.desc-morph .desc-dialog-card'),
    drops: [...document.querySelectorAll('.desc-morph-drop')].map((d) => { const r = d.getBoundingClientRect();
      return [r.left, r.top, r.width, r.height]; }),
    vw: document.documentElement.clientWidth, vh: document.documentElement.clientHeight };
}"""


def _near(a, b, tol=1.5):
    return a is not None and b is not None and all(abs(x - y) <= tol for x, y in zip(a, b))


def test_the_window_grows_out_of_the_info_button_and_melts_back_into_it(browser):
    """בפתיחה הצורה מתחילה בדיוק על ℹ️ ומגיעה למרכז; בסגירה היא חוזרת בדיוק אליו, ואז השכבה יורדת."""
    dp = _desc_page(browser)
    try:
        dp.open()
        dp.freeze_at(0)
        start = dp.page.evaluate(BOXES_JS)
        assert _near(start["body"], start["info"]), start
        dp.page.evaluate("() => document.getAnimations().forEach((a) => a.play())")
        dp.settle()
        end = dp.page.evaluate(BOXES_JS)
        cx, cy = end["card"][0] + end["card"][2] / 2, end["card"][1] + end["card"][3] / 2
        assert abs(cx - end["vw"] / 2) <= 1 and abs(cy - end["vh"] / 2) <= 1, end
        assert _near(end["body"], end["card"]), end
        dp.page.click("dialog.desc-dialog .desc-dialog-actions .btn")
        dp.freeze_at(10_000)
        back = dp.page.evaluate(BOXES_JS)
        assert _near(back["body"], back["info"]), back
        dp.page.evaluate("() => document.getAnimations().forEach((a) => a.play())")
        dp.page.wait_for_function("() => !document.querySelector('.desc-morph')")
        assert dp.page.evaluate("() => document.querySelector('.desc-info').getAttribute('style') || ''") == ""
        assert dp.page.evaluate("() => document.querySelector('.desc-info__glyph').getAttribute('style') || ''") == ""
        assert not dp.errors, dp.errors
    finally:
        dp.close()


#: הגוף, הכרטיס וההעתק מיד לפני הלחיצה ההפוכה ומיד אחריה — באותו פריים, בלי לחכות לציור.
REVERSE_JS = """(clickSel) => {
  const box = (el) => { if (!el) return null; const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; };
  const q = (s) => document.querySelector(s);
  const before = { body: box(q('.desc-morph-body')), card: box(q('dialog.desc-dialog .desc-dialog-card')),
    clone: box(q('.desc-morph .desc-dialog-card')) };
  q(clickSel).click();
  const after = { body: box(q('.desc-morph-body')), card: box(q('dialog.desc-dialog .desc-dialog-card')),
    clone: box(q('.desc-morph .desc-dialog-card')), open: !!q('dialog.desc-dialog[open]'),
    stages: document.querySelectorAll('.desc-morph').length };
  return { before, after };
}"""

DIST_JS = """() => { const i = document.querySelector('.collection-card .desc-info').getBoundingClientRect();
  const b = document.querySelector('.desc-morph-body').getBoundingClientRect();
  return Math.hypot(b.left + b.width / 2 - (i.left + i.width / 2), b.top + b.height / 2 - (i.top + i.height / 2)); }"""


def _reverse_mid_growth(browser, **opts):
    dp = _desc_page(browser, **opts)
    try:
        dp.open()
        dp.freeze_at(60)
        r = dp.page.evaluate(REVERSE_JS, "dialog.desc-dialog .desc-dialog-actions .btn")
        d0 = dp.page.evaluate(DIST_JS)
        dp.freeze_at(150)
        r["closer"] = dp.page.evaluate(DIST_JS) < d0 - 20
        r["errors"] = dp.errors
        return r
    finally:
        dp.close()


def test_closing_mid_growth_turns_back_from_where_it_is(browser):
    """"סגור" באמצע הצמיחה: החלון נסגר מיד, ההעתק של הכרטיס מתחיל בדיוק מהקופסה שלו באותו רגע, הגוף לא קופץ —
    ומשם הצורה חוזרת אל ℹ️."""
    r = _reverse_mid_growth(browser)
    b, a = r["before"], r["after"]
    assert b["card"][2] < 300, ("בקרה: הלחיצה באמת באמצע הצמיחה", r)
    assert not a["open"] and a["card"] is None, r
    assert _near(a["clone"], b["card"]), r
    assert _near(a["body"], b["body"]), r
    assert r["closer"], r
    assert not r["errors"], r


def test_without_reading_the_current_box_the_reversal_jumps(browser):
    """ריצת בקרה: כשההעתק מתחיל מהקופסה הסופית של הכרטיס ולא מזו שמצוירת עכשיו, הוא קופץ."""
    r = _reverse_mid_growth(browser, mutations={"js/collections.js": [
        ("const snap = M ? { box: descBoxNow(s.card),", "const snap = M ? { box: fitDescCard(s),")]})
    assert not _near(r["after"]["clone"], r["before"]["card"]), r


def _reverse_mid_close(browser, **opts):
    dp = _desc_page(browser, **opts)
    try:
        dp.open()
        dp.settle()
        dp.page.click("dialog.desc-dialog .desc-dialog-actions .btn")
        dp.freeze_at(100)
        r = dp.page.evaluate(REVERSE_JS, ".collection-card .desc-info")
        r["errors"] = dp.errors
        return r
    finally:
        dp.close()


def test_reopening_mid_close_turns_back_from_where_it_is(browser):
    """ℹ️ באמצע הסגירה: החלון נפתח שוב, הכרטיס מתחיל בדיוק מהקופסה של ההעתק, הגוף לא קופץ, ויש שכבה אחת."""
    r = _reverse_mid_close(browser)
    b, a = r["before"], r["after"]
    assert b["clone"] is not None and 40 < b["clone"][2] < 380, ("בקרה: הלחיצה באמת באמצע הסגירה", r)
    assert a["open"] and a["stages"] == 1, r
    assert _near(a["card"], b["clone"]), r
    assert _near(a["body"], b["body"]), r
    assert not r["errors"], r


def test_without_the_reversal_a_click_mid_close_starts_over_from_the_button(browser):
    """ריצת בקרה: בלי המסלול של היפוך, לחיצה על ℹ️ באמצע הסגירה בונה צורה חדשה מ-ℹ️, והגוף קופץ."""
    r = _reverse_mid_close(browser, mutations={"js/collections.js": [
        ("const reverse = prev && prev.btn === btn && prev.phase === 'closing' ? descMotion(btn) : null;", "const reverse = null;")]})
    assert not _near(r["after"]["body"], r["before"]["body"]), r


#: לכל פריים בסגירה: המרחק בין קצה כל טיפה לקופסה של הגוף (0 — נוגעת בו או בתוכו). והמשך של כל טיפה, מה-``style``.
GAP_JS = """async () => {
  const q = (s) => document.querySelector(s);
  const info = q('.collection-card .desc-info').getBoundingClientRect();
  const ic = [info.left + info.width / 2, info.top + info.height / 2];
  const dists = [...document.querySelectorAll('.desc-morph-drop')].map((d) => { const r = d.getBoundingClientRect();
    return Math.hypot(r.left + r.width / 2 - ic[0], r.top + r.height / 2 - ic[1]); });
  q('dialog.desc-dialog .desc-dialog-actions .btn').click();
  const ms = (v) => parseFloat(v) * (/ms$/.test(v) ? 1 : 1000);
  const durations = [...document.querySelectorAll('.desc-morph-drop')].map((d) => ms(d.style.transitionDuration));
  const anims = document.getAnimations(); anims.forEach((a) => a.pause());
  let worst = 0;
  for (let t = 0; t <= 480; t += 8) {
    anims.forEach((a) => { a.currentTime = t; });
    const b = q('.desc-morph-body').getBoundingClientRect();
    document.querySelectorAll('.desc-morph-drop').forEach((d) => { const r = d.getBoundingClientRect();
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const dx = Math.max(b.left - cx, 0, cx - b.right), dy = Math.max(b.top - cy, 0, cy - b.bottom);
      worst = Math.max(worst, Math.hypot(dx, dy) - r.width / 2); });
  }
  return { worst, dists, durations };
}"""


def _drop_gaps(browser, viewport, **opts):
    dp = _desc_page(browser, viewport=viewport, **opts)
    try:
        dp.open()
        dp.settle()
        r = dp.page.evaluate(GAP_JS)
        assert not dp.errors, dp.errors
        return r
    finally:
        dp.close()


@pytest.mark.parametrize("viewport", [(1024, 1366), (1366, 1024), (820, 1180)])
def test_drops_trail_the_body_without_breaking_away(browser, viewport):
    """בסגירה כל טיפה נגררת אחרי הגוף ואינה מתנתקת ממנו (הערת המשתמש) — בטאבלט לאורך ולרוחב, שבו הדרך מהמרכז אל ℹ️
    ארוכה. המשך של כל טיפה הוא ``descClose`` ועוד ``lateOver`` חלקי המרחק שלה, עד ``lateMax`` (``MOTION.descDropClose``)."""
    r = _drop_gaps(browser, viewport)
    assert r["worst"] <= 12, r
    for dist, ms in zip(r["dists"], r["durations"]):
        assert abs(ms - round(320 + min(120, 13000 / dist))) <= 1, r


def test_on_the_component_curve_the_drops_break_away(browser):
    """ריצת בקרה: כשהטיפות נעות בעקומה של הרכיב (``cubic-bezier(.5,0,.3,1)``) ולא בזו של הגוף, הן מתנתקות ממנו בדרך
    הארוכה — הסיבה שהעקומה של הגוף נבחרה (``MOTION.descDropClose``)."""
    r = _drop_gaps(browser, (1024, 1366), mutations={"js/collections.js": [
        ("descTr(['transform'], C.duration + late, C.easing)", "descTr(['transform'], C.duration + late, 'cubic-bezier(.5, 0, .3, 1)')")]})
    assert r["worst"] > 50, r


# --- המצב, המקלדת והפחתת תנועה ---------------------------------------------------------------------------------

STATE_JS = """() => ({ dialog: !!document.querySelector('dialog.desc-dialog'), stage: !!document.querySelector('.desc-morph'),
  focus: document.activeElement && document.activeElement.className, modal: !!document.querySelector('dialog:modal') })"""


def test_closing_changes_the_state_at_once(browser):
    """"סגור": החלון יורד מיד והמיקוד חוזר ל-ℹ️ — העמוד כבר לא אינרטי בזמן שהצורה עוד בדרך — והשכבה יורדת כשהיא מגיעה."""
    dp = _desc_page(browser)
    try:
        dp.open()
        assert dp.page.evaluate("() => document.activeElement.textContent") == "סגור"
        dp.page.click("dialog.desc-dialog .desc-dialog-actions .btn")
        s = dp.page.evaluate(STATE_JS)
        assert s == {"dialog": False, "stage": True, "focus": "desc-info", "modal": False}, s
        dp.page.wait_for_function("() => !document.querySelector('.desc-morph')")
        assert not dp.errors, dp.errors
    finally:
        dp.close()


@pytest.mark.parametrize("how", ["escape", "backdrop"])
def test_escape_and_the_backdrop_close_it(browser, how):
    dp = _desc_page(browser)
    try:
        dp.open()
        dp.settle()
        if how == "escape":
            dp.page.keyboard.press("Escape")
        else:
            dp.page.mouse.click(8, 8)
        s = dp.page.evaluate(STATE_JS)
        assert not s["dialog"] and s["focus"] == "desc-info", s
    finally:
        dp.close()


def test_with_reduced_motion_the_window_just_appears_and_goes(browser):
    """מי שביקש פחות תנועה מקבל את אותו חלון, בלי אף תנועה: אין ``transition``, אין צורה, והסגירה מורידה הכול מיד."""
    dp = _desc_page(browser, reduced_motion=True)
    try:
        dp.open()
        state = dp.page.evaluate("""() => ({ anims: document.getAnimations().filter((a) => a.constructor.name === 'CSSTransition').length,
          shapeHidden: document.querySelector('.desc-morph-shape').hidden })""")
        assert state == {"anims": 0, "shapeHidden": True}, state
        dp.page.click("dialog.desc-dialog .desc-dialog-actions .btn")
        assert dp.page.evaluate(STATE_JS) == {"dialog": False, "stage": False, "focus": "desc-info", "modal": False}
        assert not dp.errors, dp.errors
    finally:
        dp.close()


LONG = "שורה ארוכה בתיאור הקובץ, כדי שהחלון יצטרך לגלול. " * 60
FIT_JS = """() => { const c = document.querySelector('dialog.desc-dialog .desc-dialog-card').getBoundingClientRect();
  const b = document.querySelector('dialog.desc-dialog .desc-dialog-actions .btn').getBoundingClientRect();
  const t = document.querySelector('dialog.desc-dialog .desc-dialog-text');
  return { top: c.top, bottom: c.bottom, vh: document.documentElement.clientHeight, btnBottom: b.bottom,
    scrolls: t.scrollHeight > t.clientHeight + 1 }; }"""


def _fit(browser, **opts):
    dp = _desc_page(browser, viewport=(844, 390), description=LONG, **opts)
    try:
        dp.open()
        dp.settle()
        return dp.page.evaluate(FIT_JS)
    finally:
        dp.close()


def test_a_long_description_scrolls_inside_a_window_that_fits_the_screen(browser):
    """בטלפון לרוחב, עם תיאור ארוך: החלון בתוך המסך, "סגור" גלוי, והטקסט נגלל בתוכו (H7 — תקרת הגובה במקום אחד)."""
    f = _fit(browser)
    assert f["top"] >= 7.5 and f["bottom"] <= f["vh"] - 7.5 and f["btnBottom"] <= f["vh"], f
    assert f["scrolls"], f


def test_without_the_height_cap_the_window_runs_off_the_screen(browser):
    """ריצת בקרה: בלי תקרת הגובה מ-``fitDescCard``, החלון גבוה מהמסך ו"סגור" מחוץ לו."""
    f = _fit(browser, mutations={"js/collections.js": [
        ("if (s.body.style.maxHeight !== cap) s.body.style.maxHeight = cap;", "")]})
    assert f["btnBottom"] > f["vh"], f


# --- מה שהריוויו של ה-PR העלה ------------------------------------------------------------------------------------

#: מי מצויר מעל הכרטיס: בדיקת פגיעה במרכז הכותרת, אחרי שהשכבה הוחזרה לקבל לחיצות — בדיקת פגיעה הולכת לפי סדר הציור.
ON_TOP_JS = """() => { const st = document.querySelector('.desc-morph'); st.style.pointerEvents = 'auto';
  st.querySelectorAll('*').forEach((n) => { n.style.pointerEvents = 'auto'; });
  const r = document.querySelector('dialog.desc-dialog .desc-dialog-title').getBoundingClientRect();
  return !!document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2).closest('dialog.desc-dialog'); }"""


def _without_show_modal_on_top(browser, **opts):
    dp = _desc_page(browser, **opts)
    try:
        dp.page.evaluate("() => { delete HTMLDialogElement.prototype.showModal; }")
        dp.open()
        dp.settle()
        assert not dp.errors, dp.errors
        return dp.page.evaluate(ON_TOP_JS)
    finally:
        dp.close()


def test_without_show_modal_the_window_is_drawn_above_the_stage(browser):
    """בדפדפן בלי ``showModal`` ה-``<dialog>`` נפתח ב-``open`` ואינו בשכבה העליונה — והוא עדיין מעל ``.desc-morph``."""
    assert _without_show_modal_on_top(browser)


def test_without_the_dialog_z_index_the_stage_covers_the_window(browser):
    """ריצת בקרה: בלי ה-``z-index`` של ``dialog.desc-dialog``, הצורה והרקע של השכבה מצוירים מעל החלון."""
    assert not _without_show_modal_on_top(browser, mutations={"css/collections.css": [("  z-index: 12001;\n", "")]})


#: במסך נמוך: הגובה של הטקסט מול שורה אחת שלו, והאם "סגור" נכנס בכרטיס אחרי שגוללים את החלון עד הסוף.
LOW_JS = """() => { const q = (s) => document.querySelector('dialog.desc-dialog ' + s);
  const body = q('.desc-dialog-body'), text = q('.desc-dialog-text');
  const line = parseFloat(getComputedStyle(text).lineHeight);
  const textH = text.getBoundingClientRect().height;
  body.scrollTop = body.scrollHeight;
  const c = q('.desc-dialog-card').getBoundingClientRect(), b = q('.desc-dialog-actions .btn').getBoundingClientRect();
  return { lines: textH / line, closeInside: b.top >= c.top - 0.5 && b.bottom <= c.bottom + 0.5,
    cardInside: c.top >= 0 && c.bottom <= document.documentElement.clientHeight }; }"""


def _low(browser, theme, **opts):
    dp = _desc_page(browser, theme=theme, viewport=(820, 190), description=LONG, **opts)
    try:
        dp.open()
        dp.settle()
        return dp.page.evaluate(LOW_JS)
    finally:
        dp.close()


@pytest.mark.parametrize("theme", ["classic", "dark"])
def test_on_a_very_low_screen_the_description_and_close_stay_reachable(browser, theme):
    """בגובה 190 פיקסלים הכותרת, השורה והכפתור לבדם גבוהים מהתקרה. התיאור נשאר גלוי — ארבע שורות לפחות — והחלון כולו
    נגלל, כך ש"סגור" בתוך הכרטיס, ולא חתוך בתחתיתו."""
    r = _low(browser, theme)
    assert r["lines"] >= 3.95 and r["closeInside"] and r["cardInside"], r


def test_without_the_text_floor_the_description_shrinks_away(browser):
    """ריצת בקרה: בלי הגובה המינימלי מ-``fitDescCard``, אזור התיאור מתכווץ לאפס במסך נמוך."""
    r = _low(browser, "dark", mutations={"js/collections.js": [
        ("if (s.textEl.style.minHeight !== floor) s.textEl.style.minHeight = floor;", "")]})
    assert r["lines"] < 1, r


#: גובה האזור, ומספר השורות שהתיאור תופס — מהשורות שמצוירות (``Range.getClientRects``), בלי תלות בגובה של האזור:
#: ``scrollHeight`` כולל גם את הגובה המינימלי עצמו.
SHORT_JS = """() => { const t = document.querySelector('dialog.desc-dialog .desc-dialog-text');
  const range = document.createRange(); range.selectNodeContents(t);
  const tops = new Set([...range.getClientRects()].map((r) => Math.round(r.top)));
  const line = parseFloat(getComputedStyle(t).lineHeight);
  return { box: t.getBoundingClientRect().height, lines: tops.size, content: tops.size * line, line }; }"""


def _short(browser, **opts):
    dp = _desc_page(browser, **opts)
    try:
        dp.open()
        dp.settle()
        return dp.page.evaluate(SHORT_JS)
    finally:
        dp.close()


def test_a_short_description_gets_no_empty_lines(browser):
    """הגובה המינימלי הוא ארבע שורות **או התיאור כולו, אם הוא קצר יותר** — תיאור קצר בגובה שלו, בלי רווח ריק."""
    r = _short(browser)
    assert r["lines"] < 4 and abs(r["box"] - r["content"]) <= 1, r


def test_with_a_fixed_four_line_floor_a_short_description_gets_empty_lines(browser):
    """ריצת בקרה: גובה מינימלי של ארבע שורות תמיד — תיאור קצר מקבל רווח ריק."""
    r = _short(browser, mutations={"js/collections.js": [
        ("Math.min(DESC_SHAPE.textMinLines * line, s.textEl.scrollHeight)", "DESC_SHAPE.textMinLines * line")]})
    assert r["box"] > r["content"] + r["line"], r


def _reduce_while_open(browser, **opts):
    dp = _desc_page(browser, **opts)
    try:
        dp.open()
        dp.settle()
        dp.page.emulate_media(reduced_motion="reduce")
        dp.page.click("dialog.desc-dialog .desc-dialog-actions .btn")
        return dp.page.evaluate(STATE_JS)
    finally:
        dp.close()


def test_asking_for_less_motion_while_open_closes_without_motion(browser):
    """מי שביקש פחות תנועה בזמן שהחלון פתוח מקבל סגירה בלי תנועה: השכבה יורדת מיד, כמו בפתיחה בלי תנועה."""
    s = _reduce_while_open(browser)
    assert s == {"dialog": False, "stage": False, "focus": "desc-info", "modal": False}, s


def test_with_the_motion_decided_at_opening_the_close_still_moves(browser):
    """ריצת בקרה: כשההכרעה נשארת מהפתיחה (``s.motion``), הסגירה עדיין זזה, והשכבה נשארת."""
    s = _reduce_while_open(browser, mutations={"js/collections.js": [
        ("const M = s.motion ? descMotion(s.btn) : null;", "const M = s.motion;")]})
    assert s["stage"], s


SCROLL_JS = """async () => {
  const q = (s) => document.querySelector(s);
  q('dialog.desc-dialog .desc-dialog-text').scrollTop = 300;
  const before = q('dialog.desc-dialog .desc-dialog-text').scrollTop;
  q('dialog.desc-dialog .desc-dialog-actions .btn').click();
  document.getAnimations().filter((a) => a instanceof CSSTransition).forEach((a) => { a.pause(); a.currentTime = 60; });
  const clone = q('.desc-morph .desc-dialog-text').scrollTop;
  q('.collection-card .desc-info').click();
  const reopened = q('dialog.desc-dialog .desc-dialog-text').scrollTop;
  return { before, clone, reopened };
}"""


def _scroll_carry(browser, **opts):
    dp = _desc_page(browser, viewport=(1024, 600), description=LONG, **opts)
    try:
        dp.open()
        dp.settle()
        r = dp.page.evaluate(SCROLL_JS)
        assert not dp.errors, dp.errors
        return r, dp
    except BaseException:
        dp.close()
        raise


def test_the_scroll_position_carries_through_close_and_reopen(browser):
    """תיאור ארוך שגללו בו: ההעתק בסגירה, והחלון שנפתח שוב באמצע הסגירה, מתחילים מאותו מקום — בלי קפיצה לראש התיאור.
    פתיחה רגילה, אחרי שהסגירה נגמרה, מתחילה מלמעלה."""
    r, dp = _scroll_carry(browser)
    try:
        assert r["before"] > 0 and r["clone"] == r["before"] and r["reopened"] == r["before"], r
        dp.settle()
        dp.page.click("dialog.desc-dialog .desc-dialog-actions .btn")
        dp.page.wait_for_function("() => !document.querySelector('.desc-morph')")
        dp.open()
        assert dp.page.evaluate("() => document.querySelector('dialog.desc-dialog .desc-dialog-text').scrollTop") == 0
    finally:
        dp.close()


def test_without_carrying_the_scroll_the_clone_jumps_to_the_top(browser):
    """ריצת בקרה: בלי הגלילה של ההעתק, הוא מתחיל בראש התיאור."""
    r, dp = _scroll_carry(browser, mutations={"js/collections.js": [
        ("    cloneText.scrollTop = snap.scroll.text;\n", "")]})
    dp.close()
    assert r["clone"] == 0, r


def _page_scroll_mid_close(browser, **opts):
    dp = _desc_page(browser, viewport=(1024, 700), **opts)
    try:
        dp.page.evaluate("() => { const s = document.createElement('div'); s.style.height = '3000px'; document.body.appendChild(s); }")
        dp.open()
        dp.settle()
        info0 = dp.page.evaluate("() => document.querySelector('.desc-info').getBoundingClientRect().top")
        dp.page.click("dialog.desc-dialog .desc-dialog-actions .btn")
        dp.page.mouse.wheel(0, 200)
        dp.page.wait_for_function("(t) => document.querySelector('.desc-info').getBoundingClientRect().top < t - 100", arg=info0)
        return dp.page.evaluate("() => !!document.querySelector('.desc-morph')")
    finally:
        dp.close()


def test_scrolling_the_page_mid_close_drops_the_shape(browser):
    """העמוד נגלל באמצע הסגירה (הגלילה נשארת חופשית): ℹ️ זז מהיעד, והצורה יורדת מיד — ולא נוחתת במקום שבו הוא היה."""
    assert not _page_scroll_mid_close(browser)


def test_without_watching_the_page_the_shape_lands_where_the_button_was(browser):
    """ריצת בקרה: בלי ההאזנה לגלילה בזמן הסגירה, השכבה נשארת אחרי שהעמוד נגלל."""
    assert _page_scroll_mid_close(browser, mutations={"js/collections.js": [
        ("    window.addEventListener('scroll', s.onMove, { capture: true, passive: true });\n", "")]})


RACE_JS = """async () => {
  const q = (s) => document.querySelector(s);
  q('dialog.desc-dialog .desc-dialog-actions .btn').click();
  q('.collection-card .desc-info').click();
  await new Promise((r) => setTimeout(r, 150));
  return !!q('dialog.desc-dialog[open]');
}"""


def _reopen_in_the_same_task(browser, **opts):
    dp = _desc_page(browser, **opts)
    try:
        dp.open()
        dp.settle()
        return dp.page.evaluate(RACE_JS)
    finally:
        dp.close()


def test_the_old_close_event_does_not_close_the_reopened_window(browser):
    """``close`` של ה-``<dialog>`` הקודם נשלח במשימה שאחרי הסגירה. חלון שנפתח מחדש לפני כן — ℹ️ מיד אחרי "סגור" —
    נשאר פתוח: המאזין פועל רק על ה-``<dialog>`` הנוכחי של הסשן."""
    assert _reopen_in_the_same_task(browser)


def test_without_the_current_dialog_check_the_old_close_event_closes_it(browser):
    """ריצת בקרה: בלי הבדיקה, ה-``close`` של החלון הקודם סוגר את החלון שנפתח מחדש."""
    assert not _reopen_in_the_same_task(browser, mutations={"js/collections.js": [
        ("dialog.addEventListener('close', () => { if (current()) closeDescription(s); });",
         "dialog.addEventListener('close', () => { closeDescription(s); });")]})


def test_with_less_motion_asked_while_open_the_focus_returns_to_the_button(browser):
    """ריצת בקרה למיקוד: עם ``visibility 0s`` במקום ``transition: none``, הכלל של פחות תנועה ב-``animations.css`` הופך
    אותו למעבר שמתחיל ב-``hidden``, והמיקוד אינו חוזר ל-ℹ️ — מה ש-``test_asking_for_less_motion_while_open_closes_without_motion``
    תופס."""
    s = _reduce_while_open(browser, mutations={"js/collections.js": [
        ("    s.btn.style.transition = 'none';\n    s.btn.style.visibility = 'visible';",
         "    s.btn.style.transition = 'visibility 0s';\n    s.btn.style.visibility = 'visible';")]})
    assert s["focus"] != "desc-info", s
