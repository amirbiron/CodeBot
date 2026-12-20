"""חלון אישור המחיקה של פתק (×) וההתפוררות שאחריו — בכרומיום, מול ה-CSS וה-JS האמיתיים.

**החלון** (``_openDeleteConfirm`` ב-``sticky-notes.js``) הוא משטח של הערכה, ולא משטח קשיח כמו שאר החלונות של הפתק
(הכרעת המשתמש, דצמבר 2026): אותו משטח של חלון התזכורות בבועה (``.notif-popover``), בבורר מקובץ ב-``base.html``. כאן
הוא נמדד בכל ערכה מובנית ובארבע הערכות המיובאות שהמשתמש עובד בהן, עם ריצות בקרה שמוכיחות שהבדיקה מסוגלת להיכשל.
העמוד מורכב מה-CSS האמיתי בסדר ש-``base.html`` טוען אותו: הבלוקים שלו, ``sticky-md-render.css`` ו-``sticky-notes.css``
(``extra_css``), ``high-contrast.css`` ו-``dark-mode.css``, ולערכה מיובאת — המשתנים שלה ב-``:root[data-theme="custom"]``,
כמו ``<style id="user-custom-theme">``. החלון נבנה מה-JS האמיתי, בלחיצה על ×.

**ההתפוררות** (``_crumbleNote``) — השכבה, החיתוך, הגלילה, הניקוי והפחתת התנועה.

מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``). אינו רץ ב-CI — ראו "מה לבדוק, ובמה" ב-
``docs/dev/sticky_notes_extending_ui.rst``.
"""

from __future__ import annotations

import json
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from _css_rules import template_css  # noqa: E402
from test_sticky_note_search_browser import (  # noqa: E402,F401
    FETCH_STUB, MIME, REPO_ROOT, STATIC_DIR, browser, note, playwright_instance,
)

from services.shared_theme_service import BUILTIN_THEMES  # noqa: E402
from services.theme_parser_service import (  # noqa: E402
    parse_vscode_theme, validate_and_sanitize_theme_variables,
)

BASE_TEMPLATE = REPO_ROOT / "webapp" / "templates" / "base.html"
CSS_DIR = STATIC_DIR / "css"

#: ארבע הערכות המיובאות של המשתמש (נשמרו ב-Ck, ופורסמו כציבוריות). מכל קובץ נלקחו רק המפתחות ש-``parse_vscode_theme``
#: קורא (``VSCODE_TO_CSS_MAP``), ובלוק ``variables`` כשיש — ונבדק ב-18.12.2026 שהם נותנים בדיוק את אותם משתנים כמו הקובץ
#: המלא, דרך מסלול הייבוא (``import_theme`` ב-``webapp/themes_api.py``).
IMPORTED_THEMES = {
    # morassV4 — ``morass-Tech-theme.json``
    'morass': {'colors': {'activityBar.background': '#36403b',
                'button.background': '#68875a',
                'button.foreground': '#1a1f1d',
                'dropdown.background': '#2c3431',
                'editor.background': '#313a36',
                'editor.foreground': '#e4e3e1',
                'editorWidget.background': '#485650',
                'focusBorder': '#fdec5a',
                'input.background': '#252c29',
                'input.border': '#54635d',
                'input.foreground': '#e4e3e1',
                'panel.background': '#485650',
                'panel.border': '#607169',
                'sideBar.background': '#3d4843',
                'sideBar.foreground': '#e4e3e1',
                'statusBar.background': '#fdec5a',
                'terminal.background': '#252c29',
                'terminal.foreground': '#e4e3e1',
                'titleBar.activeBackground': '#282f2c'},
     'type': 'dark',
     'variables': {'--file-card-meta-color-override': '#b5cea8',
                   '--file-description-color-override': '#e4e3e1',
                   '--file-name-color-override': '#dcdcaa',
                   '--link-color': '#7fdbca',
                   '--md-blockquote-border-override': '#E1C636',
                   '--md-heading-color-override': '#E1C636',
                   '--md-inline-code-color-override': '#b5cea8',
                   '--md-strong-color-override': '#dcdcaa',
                   '--md-subheading-color-override': '#cfd394',
                   '--primary': '#E1C636'}},
    # Cobalt Next — ``CobaltNext.json``
    'cobalt': {'colors': {'activityBar.background': '#1b2b34',
                'activityBar.border': '#1b2b34',
                'button.background': '#5fb3b3',
                'button.hoverBackground': '#4e9b9b',
                'descriptionForeground': '#d8dee9',
                'dropdown.background': '#0b151b',
                'editor.background': '#1b2b34',
                'editor.foreground': '#fff',
                'editorError.foreground': '#ed6f7d',
                'editorHoverWidget.background': '#0b151b',
                'editorWarning.foreground': '#fac863',
                'editorWidget.background': '#0f1c23',
                'focusBorder': '#ffffff',
                'input.background': '#1b2b34',
                'input.border': '#343d46',
                'input.foreground': '#fac863',
                'panel.background': '#1b2b34',
                'panel.border': '#5fb3b3',
                'sideBar.background': '#0f1c23',
                'sideBar.border': '#1b2b34',
                'sideBar.foreground': '#d8dee9',
                'statusBar.background': '#1b2b34',
                'tab.activeBackground': '#343d46',
                'tab.border': '#0b151b',
                'terminal.background': '#1b2b34',
                'terminal.foreground': '#d8dee9',
                'textLink.activeForeground': '#5a9bcf',
                'textLink.foreground': '#5a9bcf',
                'titleBar.activeBackground': '#1b2b34',
                'titleBar.inactiveBackground': '#1b2b34'},
     'type': 'dark',
     'variables': {'--collections-link-override': '#2e6161',
                   '--repo-md-code-block-bg-override': '#21313a',
                   '--repo-md-code-block-border-override': '#374751',
                   '--search-suggestion-text-override': '#2e6161'}},
    # Everforest Dark — ``everforest-dark-v2.json``
    'everforest': {'colors': {'activityBar.background': '#2d353b',
                'activityBar.border': '#475258',
                'button.background': '#a7c080',
                'button.foreground': '#2d353b',
                'button.hoverBackground': '#a7c080d0',
                'descriptionForeground': '#859289',
                'dropdown.background': '#2d353b',
                'editor.background': '#2d353b',
                'editor.foreground': '#d3c6aa',
                'editorError.foreground': '#da6362',
                'editorHoverWidget.background': '#343f44',
                'editorWarning.foreground': '#bf983d',
                'editorWidget.background': '#2d353b',
                'focusBorder': '#2d353b00',
                'input.background': '#2d353b00',
                'input.border': '#4f585e',
                'input.foreground': '#d3c6aa',
                'notificationsErrorIcon.foreground': '#e67e80',
                'notificationsInfoIcon.foreground': '#7fbbb3',
                'notificationsWarningIcon.foreground': '#dbbc7f',
                'panel.background': '#343f44',
                'panel.border': '#2d353b',
                'sideBar.background': '#2d353b',
                'sideBar.foreground': '#859289',
                'statusBar.background': '#2d353b',
                'tab.activeBackground': '#2d353b',
                'tab.border': '#2d353b',
                'terminal.foreground': '#d3c6aa',
                'testing.iconFailed': '#e67e80',
                'testing.iconPassed': '#83c092',
                'textLink.activeForeground': '#a7c080c0',
                'textLink.foreground': '#a7c080',
                'titleBar.activeBackground': '#2d353b',
                'titleBar.inactiveBackground': '#2d353b'},
     'type': 'dark',
     'variables': {'--btn-primary-text-override': '#232a2e'}},
    # Pen Paper Coffee UI — ``pen-paper-coffee-ui-v4-color-theme.json``
    'penpaper': {'colors': {'activityBar.background': '#e0dad3',
                'button.background': '#e4dcc8',
                'button.foreground': '#2a120a',
                'button.hoverBackground': '#d2b493',
                'editor.background': '#f8f6f1',
                'editor.foreground': '#2b3f6a',
                'editorWidget.background': '#ebe8df',
                'focusBorder': '#6e4e44',
                'input.background': '#f8f6f1',
                'input.foreground': '#2b3f6a',
                'notificationsErrorIcon.foreground': '#c16161',
                'notificationsWarningIcon.foreground': '#d08e25',
                'sideBar.background': '#ebe8df',
                'statusBar.background': '#e0dad3',
                'tab.border': '#e0dad3',
                'testing.iconPassed': '#8f932b',
                'textLink.activeForeground': '#6e4e44',
                'textLink.foreground': '#5e78e1',
                'titleBar.activeBackground': '#e0dad3',
                'titleBar.inactiveBackground': '#eaeaea'},
     'type': 'light',
     'variables': {'--code-search-capsule-bg-override': 'rgba(248, 246, 241, 0.25)',
                   '--code-search-capsule-focus-border-override': '#6e4e44',
                   '--code-toolbar-bg-override': 'rgba(224, 218, 211, 0.55)',
                   '--code-toolbar-border-override': 'rgba(110, 78, 68, 0.3)',
                   '--code-toolbar-hover-bg-override': 'rgba(110, 78, 68, 0.12)',
                   '--code-toolbar-text-override': '#2b3f6a',
                   '--editor-btn-bg-override': 'rgba(255, 253, 249, 0.6)',
                   '--editor-btn-border-override': 'rgba(110, 78, 68, 0.3)',
                   '--editor-btn-hover-bg-override': 'rgba(110, 78, 68, 0.12)',
                   '--editor-btn-text-override': '#2b3f6a',
                   '--editor-switch-btn-bg-override': '#e4dcc8',
                   '--editor-switch-btn-hover-bg-override': '#d2b493',
                   '--file-meta-item-bg-override': 'rgba(255, 253, 249, 0.6)',
                   '--form-field-bg-override': 'rgba(255, 253, 249, 0.6)',
                   '--form-field-border-override': 'rgba(110, 78, 68, 0.35)',
                   '--form-field-focus-border-override': '#6e4e44',
                   '--glass': 'rgba(224, 218, 211, 0.55)',
                   '--glass-border': 'rgba(110, 78, 68, 0.3)',
                   '--glass-hover': 'rgba(110, 78, 68, 0.12)',
                   '--md-search-capsule-border-override': 'rgba(110, 78, 68, 0.3)',
                   '--nested-card-bg-override': 'rgba(110, 78, 68, 0.06)',
                   '--status-pill-text-override': '#2b3f6a',
                   '--timeline-badge-text-override': '#2b3f6a',
                   '--timeline-block-bg-override': 'rgba(110, 78, 68, 0.06)',
                   '--timeline-item-border-override': 'rgba(110, 78, 68, 0.35)',
                   '--workspace-btn-bg-override': 'rgba(224, 218, 211, 0.55)',
                   '--workspace-btn-border-override': 'rgba(110, 78, 68, 0.3)'}},
}
BUILTIN = tuple(t["id"] for t in BUILTIN_THEMES)
THEMES = BUILTIN + tuple(IMPORTED_THEMES)


def _imported_vars(name: str) -> str:
    """בלוק המשתנים של ערכה מיובאת, כמו ש-``import_theme`` שומר אותו ו-``<style id="user-custom-theme">`` מציב."""
    data = IMPORTED_THEMES[name]
    variables = validate_and_sanitize_theme_variables(parse_vscode_theme(data)["variables"])
    if isinstance(data.get("variables"), dict):
        variables.update(validate_and_sanitize_theme_variables(data["variables"]))
    return ':root[data-theme="custom"] {' + "".join(f"{k}: {v};" for k, v in variables.items()) + "}"


def _theme_attrs(theme: str) -> str:
    return 'data-theme="custom" data-theme-type="custom"' if theme in IMPORTED_THEMES else f'data-theme="{theme}"'


#: ``fetch`` של המחיקה בשליטת הבדיקה: ``hold`` — הבקשה ממתינה עד ``__release``; ``fail`` — 500. כל השאר — ``FETCH_STUB``.
DELETE_CONTROL = """
(() => {
  const real = window.fetch;
  window.__deleteMode = 'ok';
  window.__held = [];
  window.__deletes = 0;
  window.__release = (ok) => window.__held.splice(0).forEach((r) => r(ok
    ? { ok: true, status: 200, json: async () => ({ ok: true }) }
    : { ok: false, status: 500, json: async () => ({ ok: false }) }));
  window.fetch = (url, opts) => {
    if (opts && opts.method === 'DELETE') {
      window.__deletes += 1;
      if (window.__deleteMode === 'hold') return new Promise((r) => window.__held.push(r));
      if (window.__deleteMode === 'fail') return Promise.resolve({ ok: false, status: 500, json: async () => ({ ok: false }) });
    }
    return real(url, opts);
  };
})();
"""


def _page_html(notes, *, theme, surface_style, base_css=None, extra_css="", wrap_style=None):
    base = template_css(BASE_TEMPLATE) if base_css is None else base_css
    sheets = "\n".join(f'<link rel="stylesheet" href="/css/{name}">' for name in
                       ("sticky-md-render.css", "sticky-notes.css", "high-contrast.css", "dark-mode.css"))
    custom = f"<style>{_imported_vars(theme)}</style>" if theme in IMPORTED_THEMES else ""
    scripts = "\n".join(f'<script src="/{s}"></script>' for s in (
        "js/admonition-icons.js", "js/utils/file-name.js", "js/utils/rtl-code.js", "js/utils/animations.js",
        "js/utils/text-highlight.js", "js/sticky-md-render.js", "js/sticky-notes.js"))
    return f"""<!doctype html>
<html dir="rtl" lang="he" {_theme_attrs(theme)}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>{base}</style>
{sheets}
{custom}
<style>body {{ margin: 0; }} {extra_css}</style>
</head><body>
{_surface(surface_style, wrap_style)}
<script>window.__NOTES = {json.dumps(notes, ensure_ascii=False)};{FETCH_STUB}{DELETE_CONTROL}</script>
{scripts}
<script>window.__mgr = new window.StickyNotesManager({{ board: 'b1',
  container: document.getElementById('boardSurface'), anchorHost: null }});</script>
</body></html>"""


def _surface(surface_style, wrap_style):
    """המשטח, ובבדיקת החיתוך — בתוך מסגרת שגוללת וחותכת (``#clipFrame``), כמו לוח שגלול באמצע."""
    surface = f'<div id="boardSurface" style="{surface_style}"></div>'
    return f'<div id="clipFrame" style="{wrap_style}">{surface}</div>' if wrap_style else surface


class DeletePage:
    """לוח עם פתקים, בערכה, ועם ``mutations`` — החלפות בקבצים שמוגשים, לריצות הבקרה."""

    def __init__(self, browser, notes, *, theme="dark", viewport=(820, 1180), mutations=None,
                 surface_style="position:relative;", reduced_motion=False, **html_opts):
        self.mutations = mutations or {}
        self.html = _page_html(notes, theme=theme, surface_style=surface_style, **html_opts)
        self.ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]},
                                       reduced_motion="reduce" if reduced_motion else "no-preference")
        # **כשל באתחול סוגר את ההקשר שכבר נפתח**, ומעלה את החריגה המקורית. בלעדיו ``close`` של הקורא אינו מגיע — הוא
        # ב-``finally`` שאחרי הבנייה — וכל אתחול שנכשל היה משאיר הקשר פתוח בדפדפן של כל הקובץ.
        try:
            self.page = self.ctx.new_page()
            self.errors: list[str] = []
            self.page.on("pageerror", lambda e: self.errors.append(str(e)))
            self.page.route("**/*", self._serve)
            self.page.goto("http://notes.test/page.html")
            for n in notes:
                self.page.wait_for_function(
                    """(nid) => { const n = document.querySelector(`.sticky-note[data-note-id="${nid}"]`);
                        return !!n && n.getAnimations().every((a) => a.playState === 'finished'); }""", arg=n["id"])
        except BaseException:
            self.ctx.close()
            raise

    def _serve(self, route):
        path = urlsplit(route.request.url).path
        if path == "/page.html":
            route.fulfill(status=200, content_type="text/html", body=self.html)
            return
        target = (STATIC_DIR / path.lstrip("/")).resolve()
        if not target.is_file() or STATIC_DIR.resolve() not in target.parents:
            route.fulfill(status=404, body="")
            return
        body = target.read_text(encoding="utf-8")
        for old, new in self.mutations.get(path.lstrip("/"), ()):
            assert body.count(old) == 1, f"בקרה: הקטע להחלפה לא נמצא פעם אחת ב-{path}: {old[:60]!r}"
            body = body.replace(old, new)
        route.fulfill(status=200, content_type=MIME.get(target.suffix, "text/plain"), body=body)

    def sel(self, nid, inner=""):
        return f'.sticky-note[data-note-id="{nid}"] {inner}'.strip()

    def press_delete(self, nid):
        """לחיצה על × של הפתק — הכפתור בשורת הפעולות שהטקסט שלו ×, כמו שהמשתמש מוצא אותו."""
        self.page.locator(self.sel(nid, ".sticky-note-actions > button"), has_text="×").click()
        self.page.wait_for_selector(".sticky-confirm-card")

    def close(self):
        self.ctx.close()


# --- הצבעים: החלון הוא משטח של הערכה --------------------------------------------------------------------------

#: הצבעים בחלון כמו שהם מצוירים, ויחסי הניגודיות של כל טקסט בו מול מה שמתחתיו (WCAG 2.1). אותה שיטה של
#: ``PANEL_COLOURS_JS`` ב-``tests/test_sticky_reminders_polling_browser.py``: הצבעים מורכבים על קנבס, כי חלקם חצי-שקופים.
#: ``surface`` — הכרטיס של הערכה על הרקע שלה, מהטוקנים של השורש: מה שהחלון אמור להיות.
COLOURS_JS = """() => {
  const card = document.querySelector('.sticky-confirm-card');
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
  const row = card.querySelector('.sticky-confirm-note'); const rowBg = layer(row, bg);
  const text = (el, under) => ratio(over(cs(el).color, under), under);
  const button = (b) => { const under = layer(b, bg); return { ratio: ratio(over(cs(b).color, under), under), bg: under }; };
  const del = button(card.querySelector('.sticky-confirm-delete'));
  return {
    bg, surface, rowBg, delBg: del.bg, luminance: Math.round(lum(bg) * 100) / 100,
    title: text(card.querySelector('.sticky-confirm-title-text'), bg),
    text: text(card.querySelector('.sticky-confirm-text'), bg),
    name: text(card.querySelector('.sticky-confirm-name'), rowBg),
    cancel: button(card.querySelector('.sticky-confirm-cancel')).ratio,
    del: del.ratio,
    paragraphs: card.querySelectorAll('p').length,
  };
}"""

NOTE = note("n1", "קניות לסוף השבוע\n- [ ] חלב", x=60, y=40, title="קניות לסוף השבוע")


def _colours(browser, theme, **opts):
    np = DeletePage(browser, [NOTE], theme=theme, **opts)
    try:
        np.press_delete("n1")
        assert not np.errors, np.errors
        return np.page.evaluate(COLOURS_JS)
    finally:
        np.close()


@pytest.mark.parametrize("theme", THEMES)
def test_the_delete_dialog_takes_the_theme_colours(browser, theme):
    """החלון הוא הכרטיס של הערכה — בכל ערכה מובנית ובארבע הערכות המיובאות — וכל טקסט בו קריא: הכותרת, ההסבר, שם
    הפתק ושני הכפתורים, 4.5:1 לפחות מול מה שמצויר מתחתם. "מחיקה" בגוון של האדום של הערכה, ולא ברקע של החלון.

    Classic — שמנת בהירה, כמו חלון התזכורות: לבן על הסגול שלה הוא 3.6:1. ניגודיות גבוהה — שחור, וכל כפתור שחור עם
    מסגרת לבנה, כמו בכל העמוד."""
    c = _colours(browser, theme)
    if theme == "classic":
        assert c["luminance"] >= 0.8, c
    elif theme == "high-contrast":
        assert c["bg"] == "rgb(0, 0, 0)", c
    else:
        assert c["bg"] == c["surface"], c
    if theme != "high-contrast":
        assert c["rowBg"] != c["bg"] and c["delBg"] != c["bg"], c
    assert c["paragraphs"] == 0, c
    low = {k: c[k] for k in ("title", "text", "name", "cancel", "del") if c[k] < 4.5}
    assert not low, (low, c)


SURFACE_GROUP = "        .sticky-confirm-card,\n        .notif-popover {"


def test_without_the_shared_surface_the_dialog_is_not_the_theme_card(browser):
    """ריצת בקרה: בלי ``.sticky-confirm-card`` בבורר המקובץ של ``base.html`` — החלון אינו הכרטיס של הערכה."""
    base = template_css(BASE_TEMPLATE)
    assert base.count(SURFACE_GROUP) == 1, "בקרה: הבורר המקובץ נמצא"
    c = _colours(browser, "everforest", base_css=base.replace(SURFACE_GROUP, "        .notif-popover {"))
    assert c["bg"] != c["surface"], c


def test_a_paragraph_in_the_dialog_takes_the_secondary_colour_and_breaks_the_test(browser):
    """ריצת בקרה: כותרת ב-``<p>`` — ``dark-mode.css`` צובע אותה ב-``--text-secondary`` של Everforest, ויוצא פחות מ-4.5."""
    c = _colours(browser, "everforest", mutations={"js/sticky-notes.js": [
        ("createEl('div', 'sticky-confirm-title')", "createEl('p', 'sticky-confirm-title')")]})
    assert c["paragraphs"] == 1 and c["title"] < 4.5, c


def test_a_solid_red_delete_button_is_unreadable_in_the_imported_themes(browser):
    """ריצת בקרה להכרעה: אדום מלא של הערכה עם טקסט לבן — מה שנראה כמו "כפתור מחיקה" רגיל — יורד מתחת ל-4.5:1."""
    mutation = {"css/sticky-notes.css": [(
        "  background: color-mix(in srgb, var(--sticky-confirm-danger) 25%, transparent);\n  color: inherit;\n",
        "  background: var(--sticky-confirm-danger);\n  color: #ffffff;\n")]}
    for theme in ("morass", "cobalt", "everforest"):
        c = _colours(browser, theme, mutations=mutation)
        assert c["del"] < 4.5, (theme, c)


# --- הזרימה ----------------------------------------------------------------------------------------------------

STATE_JS = """() => {
  const card = document.querySelector('.sticky-confirm-card');
  const q = (s) => card && card.querySelector(s);
  return card ? {
    open: true, focused: document.activeElement ? document.activeElement.textContent : null,
    del: [q('.sticky-confirm-delete').textContent, q('.sticky-confirm-delete').disabled],
    cancel: q('.sticky-confirm-cancel').disabled,
    status: q('.sticky-confirm-status').hidden ? null : q('.sticky-confirm-status').textContent,
    grew: card.getAnimations().length > 0,
  } : { open: false };
}"""


def test_the_dialog_grows_from_the_x_waits_for_the_server_and_then_closes(browser):
    """× — החלון צומח מה-× (``flip-dialog``), והמיקוד על "ביטול". "מחיקה" — "מוחק…" ושני הכפתורים כבויים, ו-Escape
    אינו סוגר. אחרי האישור החלון נסגר והפתק יורד."""
    np = DeletePage(browser, [NOTE])
    try:
        np.press_delete("n1")
        s = np.page.evaluate(STATE_JS)
        assert s["grew"] is True and s["focused"] == "ביטול", s
        np.page.evaluate("window.__deleteMode = 'hold'")
        np.page.click(".sticky-confirm-delete")
        np.page.keyboard.press("Escape")
        s = np.page.evaluate(STATE_JS)
        assert s["open"] and s["del"] == ["מוחק…", True] and s["cancel"] is True, s
        np.page.evaluate("window.__release(true)")
        np.page.wait_for_selector(".sticky-confirm-card", state="detached")
        assert np.page.query_selector(np.sel("n1")) is None
        assert np.page.evaluate("window.__mgr.notes.has('n1')") is False
        assert not np.errors, np.errors
    finally:
        np.close()


def test_a_failed_delete_keeps_the_dialog_with_the_reason(browser):
    np = DeletePage(browser, [NOTE])
    try:
        np.page.evaluate("window.__deleteMode = 'fail'")
        np.press_delete("n1")
        np.page.click(".sticky-confirm-delete")
        np.page.wait_for_function("() => !document.querySelector('.sticky-confirm-status').hidden")
        s = np.page.evaluate(STATE_JS)
        assert s["status"] == "המחיקה נכשלה — נסו שוב." and s["del"] == ["נסו שוב", False], s
        assert s["focused"] == "נסו שוב", s
        assert np.page.query_selector(np.sel("n1")) is not None
        assert np.page.query_selector(".sticky-note-crumble") is None, "כשל — בלי התפוררות"
    finally:
        np.close()


# --- ההתפוררות ------------------------------------------------------------------------------------------------

CRUMBLE_JS = """() => {
  const frames = [...document.querySelectorAll('.sticky-note-crumble')];
  return frames.map((f) => {
    const r = f.getBoundingClientRect();
    const ghost = f.querySelector('.sticky-note');
    return {
      parent: f.parentElement === document.body, fixed: getComputedStyle(f).position, z: getComputedStyle(f).zIndex,
      rect: [r.left, r.top, r.width, r.height].map(Math.round), bits: f.querySelectorAll('i').length,
      ghostId: ghost ? ghost.getAttribute('data-note-id') : 'no ghost', inert: f.inert,
      hidden: f.getAttribute('aria-hidden'),
    };
  });
}"""


@pytest.mark.parametrize("size,minimized", [((160, 120), False), ((494, 380), False), ((720, 560), False),
                                            ((494, 380), True)])
def test_the_note_crumbles_into_about_300_pieces_and_nothing_is_left(browser, size, minimized):
    """פתק קטן, בגודל ברירת המחדל (494×380), מוגדל וממוזער: כ-300 חתיכות, בשכבה ``fixed`` ב-``body``, וההעתק אינו
    פתק. בסוף — לא נשאר כלום ב-DOM."""
    n = note("n1", "שורה\n" * 30, w=size[0], h=size[1], x=60, y=40, minimized=minimized)
    np = DeletePage(browser, [n])
    try:
        np.press_delete("n1")
        np.page.click(".sticky-confirm-delete")
        frames = np.page.evaluate(CRUMBLE_JS)
        assert len(frames) == 1, frames
        f = frames[0]
        assert f["parent"] and f["fixed"] == "fixed" and f["z"] == "1200" and f["inert"] is True, f
        assert f["hidden"] == "true" and f["ghostId"] is None, f
        assert 280 <= f["bits"] <= 320, f
        assert np.page.evaluate("document.querySelectorAll('.sticky-note[data-note-id]').length") == 0
        np.page.wait_for_selector(".sticky-note-crumble", state="detached", timeout=5000)
        assert np.page.evaluate("document.querySelectorAll('.sticky-note').length") == 0
        assert not np.errors, np.errors
    finally:
        np.close()


def test_a_note_at_the_left_edge_does_not_add_horizontal_scroll(browser):
    """החתיכות עפות שמאלה. בעמוד מימין לשמאל מה שיוצא משמאל מרחיב את הגלילה — עם ``fixed`` לא."""
    n = note("n1", "שורה\n" * 10, w=300, h=240, x=0, y=40)
    np = DeletePage(browser, [n], surface_style="position:relative;")
    try:
        before = np.page.evaluate("document.documentElement.scrollWidth")
        np.press_delete("n1")
        np.page.click(".sticky-confirm-delete")
        widest = before
        for _ in range(12):
            widest = max(widest, np.page.evaluate("document.documentElement.scrollWidth"))
            np.page.wait_for_timeout(100)
        assert widest == before, (before, widest)
    finally:
        np.close()


CLIP_JS = """() => {
  const s = document.getElementById('clipFrame'); const r = s.getBoundingClientRect();
  return [r.left + s.clientLeft, r.top + s.clientTop, s.clientWidth, s.clientHeight].map(Math.round);
}"""

#: מסגרת גוללת וחותכת מעל המשטח, כמו ``.board-surface`` בלוח, וגלולה כך שחצי מהפתק מוסתר מעליה.
CLIP_FRAME = "overflow:auto; height:300px; margin-top:200px;"
TALL_SURFACE = "position:relative; height:1400px;"
SCROLL_THE_FRAME = "document.getElementById('clipFrame').scrollTop = 160"


def test_the_crumble_is_clipped_where_the_note_is_clipped(browser):
    """פתק שחציו גלול מחוץ למשטח: השכבה נחתכת בדיוק לאזור שבו המשטח מראה אותו — ולא קופצת מעל מה שמעליו."""
    n = note("n1", "שורה\n" * 10, w=300, h=240, x=60, y=40)
    np = DeletePage(browser, [n], surface_style=TALL_SURFACE, wrap_style=CLIP_FRAME)
    try:
        np.page.evaluate(SCROLL_THE_FRAME)
        hidden = np.page.evaluate("""() => document.querySelector('.sticky-note[data-note-id="n1"]')
            .getBoundingClientRect().top < document.getElementById('clipFrame').getBoundingClientRect().top""")
        assert hidden, "בקרה: ראש הפתק גלול אל מעל המסגרת"
        clip = np.page.evaluate(CLIP_JS)
        np.press_delete("n1")
        np.page.click(".sticky-confirm-delete")
        frames = np.page.evaluate(CRUMBLE_JS)
        assert frames and frames[0]["rect"] == clip, (frames, clip)
    finally:
        np.close()


def test_without_the_clip_the_crumble_leaks_out_of_the_surface(browser):
    """ריצת בקרה: השכבה ממלאת את כל המסך במקום את האזור שהמשטח מראה."""
    n = note("n1", "שורה\n" * 10, w=300, h=240, x=60, y=40)
    np = DeletePage(browser, [n], surface_style=TALL_SURFACE, wrap_style=CLIP_FRAME, mutations={"js/sticky-notes.js": [(
        "return this._clipBoxOf(el, { left: 0, top: 0, right: html.clientWidth, bottom: html.clientHeight });",
        "return { left: 0, top: 0, right: html.clientWidth, bottom: html.clientHeight };")]})
    try:
        np.page.evaluate(SCROLL_THE_FRAME)
        clip = np.page.evaluate(CLIP_JS)
        np.press_delete("n1")
        np.page.click(".sticky-confirm-delete")
        frames = np.page.evaluate(CRUMBLE_JS)
        assert frames and frames[0]["rect"] != clip, (frames, clip)
    finally:
        np.close()


#: גולל כל אלמנט בפתק שיש בו מה לגלול בציר שנבדק, **מסמן אותו** (``data-scrolled``, ש-``cloneNode`` מעתיק) ומחזיר את
#: ההיסט שלו כמו שהדפדפן קרא אותו אחרי הגלילה — עם הסימן: ``scrollLeft`` של אלמנט מימין לשמאל שלילי.
SCROLL_IT_JS = """([axis, size, client]) => { const n = document.querySelector('.sticky-note[data-note-id="n1"]');
  const seen = {};
  [...n.querySelectorAll('*')].forEach((el, i) => {
    if (el[size] <= el[client] + 40) return;
    el[axis] = (axis === 'scrollLeft' && getComputedStyle(el).direction === 'rtl') ? -200 : 200;
    el.dataset.scrolled = String(i);
    seen[i] = el[axis];
  });
  return seen; }"""
#: ההיסט של כל אחד מהאלמנטים המסומנים — בהעתק שמתפורר.
SCROLLED_JS = """(axis) => { const ghost = document.querySelector('.sticky-note-crumble .sticky-note'); const seen = {};
  for (const el of ghost.querySelectorAll('[data-scrolled]')) seen[el.dataset.scrolled] = el[axis];
  return seen; }"""
#: פתק ארוך (גלילה לגובה, בשדה), וטבלה רחבה (גלילה לרוחב, ב-``.sticky-md-table-wrap``; בלוק קוד בפתק שובר שורות). הצ'קבוקס
#: מעביר את הפתק לתצוגה, שבה הטבלה מרונדרת.
WIDE_TABLE = ("| " + " | ".join(f"עמודה {i}" for i in range(16)) + " |\n|" + "---|" * 16 + "\n| "
              + " | ".join("תא ארוך למדי" for _ in range(16)) + " |")
SCROLL_NOTES = {
    "scrollTop": note("n1", "\n".join(f"שורה {i}" for i in range(80)), w=300, h=240, x=60, y=40),
    "scrollLeft": note("n1", "- [ ] משימה\n\n" + WIDE_TABLE, w=300, h=240, x=60, y=40),
}
SCROLL_COPY = (
    "        if (node.scrollTop) twin.scrollTop = node.scrollTop;\n"
    "        if (node.scrollLeft) twin.scrollLeft = node.scrollLeft;\n"
)


@pytest.mark.parametrize("axis", ["scrollTop", "scrollLeft"])
@pytest.mark.parametrize("copy_scroll", [True, False], ids=["the-code", "control-without-the-copy"])
def test_a_scrolled_note_crumbles_from_where_it_was_scrolled(browser, copy_scroll, axis):
    """``cloneNode`` אינו מעתיק גלילה — לא לגובה ולא לרוחב. **כל אלמנט שנגלל, ובהעתק אותו אלמנט באותו היסט**, עם הסימן
    שלו: לא "יש בהעתק משהו גלול", שהיה עובר גם אם הגלילה הגיעה לאלמנט אחר. בלי ההעתקה (ריצת הבקרה) ההעתק של פתק ארוך
    שגלול באמצע קופץ לראש, וטבלה שגלולה לרוחב קופצת להתחלה."""
    mutations = {} if copy_scroll else {"js/sticky-notes.js": [(SCROLL_COPY, "")]}
    size, client = ("scrollHeight", "clientHeight") if axis == "scrollTop" else ("scrollWidth", "clientWidth")
    np = DeletePage(browser, [SCROLL_NOTES[axis]], mutations=mutations)
    try:
        scrolled = np.page.evaluate(SCROLL_IT_JS, [axis, size, client])
        assert scrolled and all(abs(v) >= 150 for v in scrolled.values()), f"בקרה: בפתק נגלל משהו ב-{axis} ({scrolled})"
        np.press_delete("n1")
        np.page.click(".sticky-confirm-delete")
        copied = np.page.evaluate(SCROLLED_JS, axis)
        assert copied.keys() == scrolled.keys(), (scrolled, copied)
        if copy_scroll:
            assert copied == scrolled, (scrolled, copied)
        else:
            assert all(v == 0 for v in copied.values()), (scrolled, copied)
    finally:
        np.close()


#: עוצר את כל התנועה במסגרות של ההתפוררות — כדי שהשכבה הראשונה לא תצא בזמן שהשנייה נבנית, כמה שהדפדפן איטי.
PAUSE_CRUMBLES_JS = """() => document.querySelectorAll('.sticky-note-crumble')
  .forEach((f) => f.getAnimations({ subtree: true }).forEach((a) => a.pause()))"""
FINISH_CRUMBLES_JS = """() => document.querySelectorAll('.sticky-note-crumble')
  .forEach((f) => f.getAnimations({ subtree: true }).forEach((a) => a.finish()))"""


def test_two_quick_deletes_both_crumble_and_clean_up(browser):
    """שתי מחיקות ברצף: שתי שכבות בו-זמנית, וכל אחת יוצאת כשהתנועה שלה נגמרת. **התנועה נעצרת מיד כשכל שכבה נבנית**, ורק
    בסוף מושלמת — אחרת השכבה הראשונה יכלה לצאת לפני שהחלון השני נפתח ונסגר (הצמיחה שלו לבדה 500ms), והבדיקה הייתה תלויה
    במהירות המכונה."""
    notes = [note("n1", "א", x=60, y=40), note("n2", "ב", x=400, y=40)]
    np = DeletePage(browser, notes)
    try:
        for count, nid in enumerate(("n1", "n2"), start=1):
            np.press_delete(nid)
            np.page.click(".sticky-confirm-delete")
            np.page.wait_for_function("(n) => document.querySelectorAll('.sticky-note-crumble').length === n", arg=count)
            np.page.evaluate(PAUSE_CRUMBLES_JS)
            assert np.page.query_selector(np.sel(nid)) is None
        assert len(np.page.evaluate(CRUMBLE_JS)) == 2
        np.page.evaluate(FINISH_CRUMBLES_JS)
        np.page.wait_for_function("() => !document.querySelector('.sticky-note-crumble')", timeout=5000)
        assert not np.errors, np.errors
    finally:
        np.close()


def test_reduced_motion_removes_the_note_without_a_crumble(browser):
    np = DeletePage(browser, [NOTE], reduced_motion=True)
    try:
        np.press_delete("n1")
        assert np.page.evaluate(STATE_JS)["grew"] is False, "החלון פשוט מופיע"
        np.page.click(".sticky-confirm-delete")
        np.page.wait_for_selector(np.sel("n1"), state="detached")
        assert np.page.query_selector(".sticky-note-crumble") is None
    finally:
        np.close()


def test_a_note_leaving_any_other_way_does_not_crumble(browser):
    """ארכיון, העברה ללוח, הסרה מעמוד הקבצים ומחיקה ממקום אחר — כולם עוברים ב-``_removeNoteLocally``, ולא מתפוררים."""
    np = DeletePage(browser, [NOTE])
    try:
        np.page.evaluate("""() => window.__mgr._removeNoteLocally(
            document.querySelector('.sticky-note[data-note-id="n1"]'), { stillOnServer: true })""")
        assert np.page.query_selector(np.sel("n1")) is None
        assert np.page.query_selector(".sticky-note-crumble") is None
    finally:
        np.close()


#: הקצה העליון של ההעתק בתחילת ההתפוררות — כמה פיקסלים מעל הפתק נשארים גלויים (``clip-path`` של המסגרת הראשונה).
REACH_JS = """() => {
  const ghost = document.querySelector('.sticky-note-crumble .sticky-note');
  const first = ghost.getAnimations()[0].effect.getKeyframes()[0].clipPath;
  return Number(/inset\\(\\s*-([\\d.]+)px/.exec(first)[1]);
}"""
BUBBLES_JS = """() => { const n = document.querySelector('.sticky-note[data-note-id="n1"]'); const top = n.getBoundingClientRect().top;
  return Math.max(...[...n.querySelectorAll('.sticky-thread-bubble')].map((b) => top - b.getBoundingClientRect().top)); }"""
THREADED = note("n1", "גוף", w=340, h=220, x=60, y=90, title="עם שרשור",
                threads=[{"id": "t1", "number": 1, "status": "open", "comment_count": 2}])


@pytest.mark.parametrize("measured", [True, False], ids=["the-code", "control-fixed-30"])
def test_thread_bubbles_above_the_note_stay_whole_until_the_wipe_reaches_them(browser, measured):
    """הבועות יושבות מעל הפתק (``.sticky-note-outside``). ההעתק נחתך מעליו במרחק שנמדד עד אליהן, ולא ב-30 קבועים —
    שבריצת הבקרה חותכים את ראש הבועה כבר בפריים הראשון."""
    # הקטע כולל את השורה שלפניו: לולאה זהה על ``.sticky-note-outside`` יושבת גם ב-``_offlineObstacles``, ובלי השורה
    # הבקרה לא מצאה קטע אחד בדיוק ונכשלה לפני שבדקה משהו.
    mutations = {} if measured else {"js/sticky-notes.js": [(
        "let reachTop = 30, reachBottom = 40, reachLeft = 30;\n"
        "      for (const part of el.querySelectorAll('.sticky-note-outside')) {",
        "let reachTop = 30, reachBottom = 40, reachLeft = 30;\n      for (const part of []) {")]}
    np = DeletePage(browser, [THREADED], mutations=mutations)
    try:
        bubbles = np.page.evaluate(BUBBLES_JS)
        assert bubbles > 30, f"בקרה: הבועה בולטת יותר מ-30 פיקסלים מעל הפתק ({bubbles})"
        np.press_delete("n1")
        np.page.click(".sticky-confirm-delete")
        reach = np.page.evaluate(REACH_JS)
        assert (reach >= bubbles) is measured, (reach, bubbles)
    finally:
        np.close()


# --- מודאלי באמת: מלכודת המיקוד, גובה המסך, ופירוק המנהל -------------------------------------------------------

#: איפה המיקוד אחרי כל ``Tab`` — בתוך החלון, מחוץ לעמוד (``hasFocus`` שקרי: אחרי הכפתור האחרון כרומיום מעביר אותו
#: לממשק של הדפדפן עצמו, ו-``activeElement`` חוזר ל-``body``; זה נמדד, וגם בריצת הבקרה זה קורה), או על משהו בעמוד
#: שמאחורי החלון (ועל מה).
TAB_WALK_JS = """() => { const m = document.querySelector('.sticky-confirm-modal'); const a = document.activeElement;
  if (!document.hasFocus()) return 'browser-ui';
  return m && m.contains(a) ? 'inside' : (a ? (a.className || a.tagName) : 'none'); }"""
NOT_MODAL = {"js/sticky-notes.js": [(
    "      if (typeof modal.showModal === 'function') modal.showModal();\n      else modal.setAttribute('open', '');",
    "      modal.setAttribute('open', '');")]}


@pytest.mark.parametrize("modal", [True, False], ids=["the-code", "control-open-without-showModal"])
def test_focus_stays_in_the_dialog_and_the_page_behind_is_inert(browser, modal):
    """``showModal`` — כל השאר אינרטי, ו-``Tab`` אינו יוצא מהחלון אל הכפתורים של הפתק שמאחוריו. ריצת הבקרה פותחת אותו
    ב-``open`` רגיל, כמו ה-``div`` שהיה כאן, ו-``Tab`` מגיע לפתק."""
    np = DeletePage(browser, [NOTE], mutations={} if modal else NOT_MODAL)
    try:
        np.press_delete("n1")
        walk = []
        for _ in range(8):
            np.page.keyboard.press("Tab")
            walk.append(np.page.evaluate(TAB_WALK_JS))
        outside = [w for w in walk if w not in ("inside", "browser-ui")]
        if modal:
            assert not outside, walk
            assert np.page.evaluate("document.querySelector('.sticky-note').inert") is False, "האינרטיות של הדפדפן, לא מסומנת"
            assert np.page.evaluate("document.querySelector('.sticky-confirm-modal').matches(':modal')") is True
        else:
            assert outside, walk
    finally:
        np.close()


#: המיקוד בזמן ההמתנה — על הכרטיס, והאם הטבעת שלו מצוירת.
CARD_RING_JS = """() => { const c = document.querySelector('.sticky-confirm-card'); const cs = getComputedStyle(c);
  return { onCard: document.activeElement === c, visible: c.matches(':focus-visible'), ring: cs.outlineStyle }; }"""
NO_RING = {"css/sticky-notes.css": [(
    ".sticky-confirm-icon svg{", ".sticky-confirm-card:focus{ outline: none; }\n.sticky-confirm-icon svg{")]}


@pytest.mark.parametrize("ring", [True, False], ids=["the-code", "control-outline-none"])
def test_while_waiting_the_focus_on_the_card_is_visible_to_keyboard_users_only(browser, ring):
    """בזמן ההמתנה שני הכפתורים כבויים, והמיקוד עובר לכרטיס. מי שהגיע ל"מחיקה" ב-Tab ולחץ Enter רואה עליו טבעת
    (``:focus-visible`` של הדפדפן); מי שלחץ בעכבר — לא. ריצת הבקרה מחזירה את ``outline: none`` שהיה על הכרטיס, ואז גם
    מי שבמקלדת אינו רואה איפה המיקוד."""
    np = DeletePage(browser, [NOTE], mutations={} if ring else NO_RING)
    try:
        np.page.evaluate("window.__deleteMode = 'hold'")
        np.press_delete("n1")
        np.page.keyboard.press("Tab")
        assert np.page.evaluate("document.activeElement.textContent") == "מחיקה"
        np.page.keyboard.press("Enter")
        keys = np.page.evaluate(CARD_RING_JS)
        assert keys["onCard"] is True and keys["visible"] is True, keys
        assert (keys["ring"] != "none") is ring, keys
    finally:
        np.close()
    np = DeletePage(browser, [NOTE], mutations={} if ring else NO_RING)
    try:
        np.page.evaluate("window.__deleteMode = 'hold'")
        np.press_delete("n1")
        np.page.click(".sticky-confirm-delete")
        mouse = np.page.evaluate(CARD_RING_JS)
        assert mouse == {"onCard": True, "visible": False, "ring": "none"}, mouse
    finally:
        np.close()


def test_escape_closes_the_idle_dialog_and_gives_the_focus_back_to_the_x(browser):
    np = DeletePage(browser, [NOTE])
    try:
        np.press_delete("n1")
        np.page.keyboard.press("Escape")
        np.page.wait_for_selector(".sticky-confirm-modal", state="detached")
        assert np.page.evaluate("document.activeElement.textContent") == "×"
        assert np.page.query_selector(np.sel("n1")) is not None
    finally:
        np.close()


#: הכרטיס במסך נמוך — טלפון לרוחב — עם שם ארוך וסיבה של כשל. האם הוא בתוך המסך, ונגלל.
SHORT_SCREEN_JS = """() => { const c = document.querySelector('.sticky-confirm-card'); const r = c.getBoundingClientRect();
  return { top: Math.round(r.top), bottom: Math.round(r.bottom), vh: innerHeight, scrolls: c.scrollHeight > c.clientHeight }; }"""
LONG_NAME = note("n1", "גוף", x=20, y=20, w=200, h=150, title="שם ארוך מאוד של פתק שממשיך וממשיך " * 2)


@pytest.mark.parametrize("capped", [True, False], ids=["the-code", "control-without-the-cap"])
def test_on_a_short_screen_the_card_stays_inside_and_scrolls(browser, capped):
    """בגובה 260 (טלפון לרוחב), עם שם ארוך וסיבה של כשל: הכרטיס בתוך המסך ונגלל, ו"נסו שוב" נגיש. בלי התקרה (ריצת
    הבקרה) הכרטיס יוצא מהמסך, והכפתורים מחוץ לו."""
    mutations = {} if capped else {"css/sticky-notes.css": [("  max-block-size: calc(100% - 16px);\n  overflow-y: auto;\n", "")]}
    np = DeletePage(browser, [LONG_NAME], viewport=(700, 260), mutations=mutations)
    try:
        np.page.evaluate("window.__deleteMode = 'fail'")
        np.press_delete("n1")
        np.page.click(".sticky-confirm-delete")
        np.page.wait_for_function("() => !document.querySelector('.sticky-confirm-status').hidden")
        box = np.page.evaluate(SHORT_SCREEN_JS)
        inside = box["top"] >= 0 and box["bottom"] <= box["vh"]
        assert inside is capped, box
        if capped:
            assert box["scrolls"] is True, box
            np.page.evaluate("window.__deleteMode = 'ok'")
            np.page.click(".sticky-confirm-delete")
            np.page.wait_for_selector(np.sel("n1"), state="detached")
    finally:
        np.close()


def test_destroying_the_manager_closes_its_dialogs_and_frees_the_page(browser):
    """פירוק המנהל (החלפת יעד) סוגר את חלון המחיקה ואת חלון התזכורת של הפתקים שלו — אחרת העמוד נשאר אינרטי מאחורי
    ``showModal`` עד רענון, ומועד של פתק שאינו נשאר במסך."""
    np = DeletePage(browser, [NOTE])
    try:
        np.press_delete("n1")
        np.page.evaluate("window.__mgr.destroy()")
        np.page.wait_for_selector(".sticky-confirm-modal", state="detached")
        assert np.page.evaluate("document.querySelectorAll('dialog[open]').length") == 0
    finally:
        np.close()
    np = DeletePage(browser, [NOTE])
    try:
        np.page.click(np.sel("n1", ".sticky-note-more"))
        np.page.click(np.sel("n1", '.sticky-note-menu-item[data-menu-item="reminder"]'))
        np.page.wait_for_selector(".sticky-reminder-modal")
        np.page.evaluate("window.__mgr.destroy()")
        np.page.wait_for_selector(".sticky-reminder-modal", state="detached")
    finally:
        np.close()
