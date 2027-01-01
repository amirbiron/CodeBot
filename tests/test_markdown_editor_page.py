"""העורך הציבורי (``/markdown-editor``), ושני הקבצים שמנועי חיפוש קוראים: ``robots.txt`` ו-``sitemap.xml``.

העמוד נועד לגולשים שמגיעים מחיפוש, כלומר מבקר בלי סשן הוא המקרה הרגיל, והטסטים מבקשים אותו מ-client חדש. מה
שנבדק כאן הוא מה שהשרת מגיש: הערכה שהעמוד מוצג בה, טקסט ההדגמה, והתגיות שמנועי חיפוש ורשתות חברתיות קוראים.
ההתנהגות בדפדפן — העורך, התצוגה החיה, הטיוטה והכפתורים — נבדקת ב-``tests/test_markdown_editor_browser.py``.
הרקע: ``docs/webapp/markdown-editor.rst``.
"""

from __future__ import annotations

import html
import json
import logging
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

import pytest
from _editor_themes import DARK_THEME, LIGHT_THEME, editor_theme_store, fake_editor_theme
from _link_preview import check_preview_image, read_preview_tags

pytest.importorskip("flask")

SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
IMAGE_NS = "http://www.google.com/schemas/sitemap-image/1.1"


class _Head(HTMLParser):
    """אוסף את מה שסורק רואה: ``<meta>``, ``<link rel=canonical>``, ה-JSON-LD, וה-textarea של העורך."""

    def __init__(self) -> None:
        super().__init__()
        self.props: dict[str, str] = {}
        self.names: dict[str, str] = {}
        self.canonical: str | None = None
        self.ld_json: list[str] = []
        self.textarea: str | None = None
        self._in = None
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("property"):
            self.props[a["property"]] = a.get("content") or ""
        if tag == "meta" and a.get("name"):
            self.names[a["name"]] = a.get("content") or ""
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href")
        if tag == "script" and a.get("type") == "application/ld+json":
            self._in, self._buf = "ld", []
        if tag == "textarea" and a.get("id") == "codeTextarea":
            self._in, self._buf = "textarea", []

    def handle_data(self, data):
        if self._in:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if self._in == "ld" and tag == "script":
            self.ld_json.append("".join(self._buf))
            self._in = None
        elif self._in == "textarea" and tag == "textarea":
            self.textarea = "".join(self._buf)
            self._in = None


@pytest.fixture
def wa():
    import webapp.app as webapp_app

    return webapp_app


@pytest.fixture
def theme_available(wa, monkeypatch):
    """שתי הערכות של העמוד קיימות. ``_load_shared_theme_for_request`` קורא ל-``_get_shared_theme_cached`` לפי שם
    בזמן הקריאה, ולכן ההחלפה במודול חלה עליו; monkeypatch מחזיר את המקור בסוף הטסט."""
    calls: list[str] = []

    def fake(theme_id):
        calls.append(theme_id)
        return fake_editor_theme(theme_id)

    monkeypatch.setattr(wa, "_get_shared_theme_cached", fake)
    return calls


def _get(wa, path="/markdown-editor"):
    # client חדש, בלי session_transaction — כמו גולש שהגיע מחיפוש
    return wa.app.test_client().get(path)


def _head(resp) -> _Head:
    parser = _Head()
    parser.feed(resp.get_data(as_text=True))
    return parser


# ---------------------------------------------------------------------------
# העמוד
# ---------------------------------------------------------------------------


def test_the_editor_answers_without_login(wa, theme_available):
    resp = _get(wa)

    # 200 ישיר ולא הפניה ל-/login
    assert resp.status_code == 200, resp.status_code
    assert resp.mimetype == "text/html"


def test_the_editor_is_exempt_from_the_global_rate_limit(wa):
    """מגבלה גורפת לפי IP חלה גם על הסורק של גוגל; עמוד שנועד לחיפוש לא יכול להיחסם לו
    (``bugbot-rules/blanket-policy-silent-block.md`` §7). אותה בדיקה גם ל-robots.txt ול-sitemap.xml.

    ``exemption_scope`` הוא מה שהמגביל עצמו שואל על כל בקשה, ולכן הבדיקה לא תלויה באחסון שלו
    (כמו ב-``tests/test_docs_index_routes.py``).
    """
    from flask_limiter import ExemptionScope

    assert wa.limiter is not None
    manager = wa.limiter.limit_manager
    for endpoint in ("markdown_editor", "robots_txt", "sitemap_xml"):
        assert manager.exemption_scope(wa.app, endpoint, None) & ExemptionScope.DEFAULT, endpoint
    # בקרה: endpoint רגיל אינו פטור, כלומר הבדיקה מסוגלת להיכשל
    assert (
        not manager.exemption_scope(wa.app, "api_docs_index_status", None) & ExemptionScope.DEFAULT
    )


class _Themes(HTMLParser):
    """מה שהעמוד שולח על הערכה: הסימון על ``<html>``, הבלוקים של הערכות לפי הסדר, הכפתור, והמזהים שבעמוד."""

    def __init__(self) -> None:
        super().__init__()
        self.mode: str | None = None
        self.styles: list[tuple] = []
        self.buttons = 0
        self.ids: list[str] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.mode = a.get("data-page-theme-mode")
        if tag == "style" and "data-page-theme" in a:
            self.styles.append((a["data-page-theme"], a.get("data-theme-id"), a.get("media"), a.get("id")))
        if "data-md-editor-theme" in a:
            self.buttons += 1
        if a.get("id"):
            self.ids.append(a["id"])
        if tag == "script" and a.get("src"):
            self.scripts.append(a["src"].split("?")[0])


def _themes(resp) -> tuple[_Themes, str]:
    body = resp.get_data(as_text=True)
    parser = _Themes()
    parser.feed(body)
    return parser, body


def test_both_themes_reach_the_browser_and_the_dark_one_is_on(wa, theme_available):
    """השרת לא יודע אם המכשיר כהה, ולכן הוא שולח את שתי הערכות: הכהה דלוקה, והבהירה כבויה. הסקריפט המוקדם ב-``base.html`` הוא
    שקובע את ``data-theme``, ולכן נבדק גם מה שהוא מקבל. המזהים ובלוק ה-JSON — רק אצל הכהה, אחרת היו כפולים."""
    parser, body = _themes(_get(wa))

    assert theme_available == ["everforest_dark", "pen_paper_coffee_ui"]
    assert "var serverTheme = 'shared:everforest_dark';" in body
    assert "var hasSharedTheme = true;" in body
    assert parser.mode == "dark"
    assert parser.styles == [
        ("dark", "everforest_dark", None, "shared-theme-override"),
        ("dark", None, None, "shared-theme-syntax"),
        ("light", "pen_paper_coffee_ui", "not all", None),
        ("light", None, "not all", None),
    ]
    for theme in (DARK_THEME, LIGHT_THEME):
        for name, value in theme["colors"].items():
            assert f"{name}: {value};" in body, (theme["id"], name)
        assert theme["syntax_css"] in body, theme["id"]
    assert parser.buttons == 1
    assert "/static/js/editor-theme.js" in parser.scripts
    assert "window.pageTheme" in body
    for name in ("shared-theme-override", "shared-theme-syntax", "shared-syntax-colors-data"):
        assert parser.ids.count(name) == 1, name


def test_the_theme_blocks_come_after_the_page_styles(wa, theme_available):
    """``split-view.css`` מצהיר על ``--split-*`` באותה ספציפיות, והמאוחר מנצח: בלוק ערכה שיוצא לפניו היה מאבד את הצבעים האלה."""
    body = _get(wa).get_data(as_text=True)

    light = body.index('data-page-theme="light"')
    assert body.index("css/split-view.css") < body.index('data-page-theme="dark"') < light
    assert light < body.index("window.pageTheme ="), "הסקריפט שבוחר חייב לראות את שתי הערכות"


@pytest.mark.parametrize(("only", "mode", "missing"), [(DARK_THEME, "dark", LIGHT_THEME), (LIGHT_THEME, "light", DARK_THEME)])
@pytest.mark.parametrize("why", ["missing", "no-colours"])
def test_with_one_theme_the_page_is_shown_in_it_without_the_button(wa, monkeypatch, caplog, only, mode, missing, why):
    """ערכה אחת זמינה — העמוד מוצג בה, בלי הכפתור ובלי הסקריפט שבוחר, ועל השנייה נרשמת אזהרה. הסימון על ``<html>`` נשאר: הוא
    שמונע מהערכה של האתר לדרוס את זו של העמוד. ערכה בלי צבעים היא כמו ערכה חסרה."""
    themes = [only] if why == "missing" else [only, {**missing, "colors": {}}]
    monkeypatch.setattr(wa, "_get_shared_theme_cached", editor_theme_store(*themes))

    with caplog.at_level(logging.WARNING):
        parser, body = _themes(_get(wa))

    assert f"var serverTheme = 'shared:{only['id']}';" in body
    assert parser.mode == mode
    assert parser.ids.count("shared-theme-override") == 1
    assert parser.styles == [] and parser.buttons == 0
    assert "window.pageTheme" not in body and "/static/js/editor-theme.js" not in parser.scripts
    warned = [r.getMessage() for r in caplog.records if "markdown_editor: shared theme" in r.getMessage()]
    assert len(warned) == 1 and missing["id"] in warned[0], warned


def test_other_pages_do_not_set_their_own_theme(wa, theme_available):
    """הסימון, הכפתור והסקריפט של העמוד הזה בלבד. עמוד אחר עם הסימון היה מפסיק להסתנכרן עם הערכה של האתר."""
    parser, body = _themes(_get(wa, "/privacy"))

    assert parser.mode is None and parser.buttons == 0 and parser.styles == []
    assert "window.pageTheme" not in body


def test_the_route_overrides_the_theme_of_a_member_with_a_custom_theme(wa, monkeypatch):
    """ערך שמועבר ל-``render_template`` גובר על מה ש-``inject_globals`` מחזיר. הבדיקה רואה את ההקשר
    שהתבנית קיבלה בפועל, אצל משתמש מחובר שיש לו ערכה מותאמת פעילה: ``custom_theme`` חייב להיות מאופס,
    אחרת צבעי התחביר של הערכה שלו היו חלים על העמוד דרך ``[data-theme-type="custom"]``.

    מסמך המשתמש מגיע מ-``_request_user_doc``, ש-``inject_globals`` קורא אחרי ``get_db`` — ושניהם מוחלפים,
    כדי לא לגעת במסד. ההרצה הראשונה היא בקרה: בלי הערכה הציבורית הראוט לא דורס כלום, והערכה של המשתמש
    כן מגיעה לתבנית. בלעדיה, טסט שההקמה שלו לא יוצרת ערכה מותאמת היה עובר גם בלי האיפוס."""
    import types

    from flask import template_rendered

    member_doc = {
        "user_id": 1,
        "ui_prefs": {"theme": "custom:mine"},
        "custom_themes": [
            {
                "id": "mine",
                "name": "Mine",
                "is_active": True,
                "variables": {"--bg-primary": "#ffffff"},
                "syntax_css": ".tok{}",
            }
        ],
    }
    monkeypatch.setattr(wa, "get_db", lambda: types.SimpleNamespace())
    monkeypatch.setattr(wa, "_request_user_doc", lambda user_id: member_doc)

    def render_as_member() -> dict:
        seen: list[dict] = []

        def record(sender, template, context, **extra):
            if template.name == "markdown_editor.html":
                seen.append(context)

        client = wa.app.test_client()
        with client.session_transaction() as sess:
            sess["user_id"] = 1
            sess["user_data"] = {"id": 1, "first_name": "חבר"}
        with template_rendered.connected_to(record, wa.app):
            resp = client.get("/markdown-editor")
        assert resp.status_code == 200, resp.status_code
        assert len(seen) == 1
        return seen[0]

    monkeypatch.setattr(wa, "_get_shared_theme_cached", lambda theme_id: None)
    control = render_as_member()
    assert (
        control["custom_theme"] and control["custom_theme"]["id"] == "mine"
    ), "ההקמה לא יצרה ערכה מותאמת"

    monkeypatch.setattr(wa, "_get_shared_theme_cached", fake_editor_theme)
    ctx = render_as_member()
    assert ctx["ui_theme"] == "shared:everforest_dark"
    assert ctx["shared_theme"]["id"] == "everforest_dark"
    assert ctx["custom_theme"] is None
    assert ctx["ui_theme_custom_id"] == ""


def test_without_any_theme_the_page_renders_the_site_theme_and_warns(wa, monkeypatch, caplog):
    """שתי הערכות נמחקו, או שהמסד לא זמין — העמוד עולה בערכה הרגילה, ולא נופל. והאזהרה נרשמת על כל אחת, כי עמוד בערכה
    הלא נכונה הוא תקלה שמישהו צריך לראות. בלי הסימון על ``<html>``: הערכה היא של האתר, ולכן היא מסתנכרנת איתו."""
    monkeypatch.setattr(wa, "_get_shared_theme_cached", lambda theme_id: None)

    with caplog.at_level(logging.WARNING):
        resp = _get(wa)

    assert resp.status_code == 200
    parser, body = _themes(resp)
    assert "var hasSharedTheme = false;" in body
    assert "shared:everforest_dark" not in body and "shared:pen_paper_coffee_ui" not in body
    assert parser.mode is None and parser.buttons == 0
    for theme_id in ("everforest_dark", "pen_paper_coffee_ui"):
        assert any("markdown_editor" in r.getMessage() and theme_id in r.getMessage() for r in caplog.records), theme_id


def test_the_demo_text_reaches_the_editor_unchanged(wa, theme_available):
    """טקסט ההדגמה עובר כמשתנה ש-Jinja מברח, ולא כתבנית. הוא כולל ``{{ __html: html }}``: ב-include היה
    נשבר הרינדור, ובלי בריחה תגית בטקסט הייתה הופכת ל-HTML של העמוד."""
    from webapp.markdown_editor import DEMO_PATH

    demo = DEMO_PATH.read_text(encoding="utf-8")
    assert "{{ __html: html }}" in demo, "הטסט נשען על התבנית הזו שבטקסט; אם הוסרה, צריך עוגן אחר"

    parser = _head(_get(wa))
    assert parser.textarea is not None, "ה-textarea של העורך לא נמצא"
    # HTMLParser מפענח את הישויות, כמו הדפדפן. הדפדפן גם משמיט שורה ריקה אחת בתחילת textarea — אין כזו כאן.
    assert not demo.startswith("\n")
    assert html.unescape(parser.textarea) == demo


def test_search_and_share_tags_point_to_the_absolute_url(wa, theme_available):
    parser = _head(_get(wa))

    url = parser.canonical
    assert url and re.match(r"^https?://[^/]+/markdown-editor$", url), url
    assert parser.props.get("og:url") == url
    for key in ("og:title", "og:description", "og:type", "og:site_name", "og:locale"):
        assert parser.props.get(key), key
    assert parser.names.get("description")

    assert len(parser.ld_json) == 1
    data = json.loads(parser.ld_json[0])
    assert data["@type"] == "WebApplication"
    assert data["url"] == url
    assert data["description"] == parser.names["description"]


def test_the_share_image_is_served_at_an_absolute_url_within_whatsapp_limits(wa, theme_available):
    """תמונת התצוגה המקדימה של הקישור לעורך: הכללים של כל עמוד עם תמונה, מ-``tests/_link_preview.py`` — כל תגית פעם אחת ובתחילת ה-HTML, והתמונה עונה בכתובת המלאה שב-``og:image``, בגודל ובסוג שהתגיות מצהירות ובתקרות של וואטסאפ."""
    client = wa.app.test_client()
    resp = client.get("/markdown-editor")
    assert resp.status_code == 200, resp.status_code

    check_preview_image(client, read_preview_tags(resp.get_data()))

def test_the_demo_is_read_on_first_use_and_a_failure_is_not_remembered(monkeypatch, tmp_path):
    """``demo_text`` לא קורא את הקובץ בזמן ייבוא (``bugbot-rules/import-time-side-effects.md``), ו-``lru_cache``
    לא שומר חריגה: קובץ שחסר בבקשה אחת יימצא בבאה. הקאש מאופס לפני ואחרי, כדי שהטסט לא ישאיר ערך משלו.
    """
    from webapp import markdown_editor as me

    me.demo_text.cache_clear()
    try:
        monkeypatch.setattr(me, "DEMO_PATH", tmp_path / "missing.md")
        with pytest.raises(FileNotFoundError):
            me.demo_text()
        (tmp_path / "missing.md").write_text("# שלום\n", encoding="utf-8")
        assert me.demo_text() == "# שלום\n"
    finally:
        me.demo_text.cache_clear()


# ---------------------------------------------------------------------------
# robots.txt ו-sitemap.xml
# ---------------------------------------------------------------------------


def test_robots_points_to_the_sitemap_and_does_not_block_static_files(wa):
    resp = _get(wa, "/robots.txt")

    assert resp.status_code == 200
    assert resp.mimetype == "text/plain"
    lines = resp.get_data(as_text=True).splitlines()
    sitemap = [line for line in lines if line.startswith("Sitemap:")]
    assert len(sitemap) == 1
    assert re.match(r"^Sitemap: https?://[^/]+/sitemap\.xml$", sitemap[0]), sitemap[0]
    # גוגל מרנדר עמוד עם ה-CSS וה-JS שלו; חסימה של /static הייתה מראה לו עמוד שבור
    disallowed = [line.split(":", 1)[1].strip() for line in lines if line.startswith("Disallow:")]
    # כלל Disallow חוסם כל נתיב שמתחיל בו, ולכן נבדק נתיב אמיתי של קובץ סטטי
    static_file = "/static/js/markdown-editor.js"
    assert not any(static_file.startswith(path) for path in disallowed if path), disallowed


def test_the_sitemap_lists_every_public_page_with_an_absolute_url(wa):
    resp = _get(wa, "/sitemap.xml")

    assert resp.status_code == 200
    assert resp.mimetype == "application/xml"
    root = ET.fromstring(resp.get_data())
    assert root.tag == f"{{{SITEMAP_NS}}}urlset"
    locs = [el.text for el in root.iter(f"{{{SITEMAP_NS}}}loc")]

    with wa.app.test_request_context("/"):
        from flask import url_for

        base = wa._webapp_base_url()
        paths = [url_for(endpoint) for endpoint in wa.SITEMAP_ENDPOINTS]
    # השוואה מדויקת ולא לפי סיומת: הנתיב של עמוד הבית הוא ``/``, ו-``endswith("/")`` עובר על כל כתובת שנגמרת בלוכסן
    assert re.match(r"^https?://[^/]+$", base), base
    assert locs == [base + path for path in paths]
    assert any(loc.endswith("/markdown-editor") for loc in locs)


def test_the_sitemap_escapes_the_url(wa, monkeypatch):
    """``<loc>`` חייב להיות מבורח (sitemaps.org). כתובת עם ``&`` הייתה הופכת את הקובץ ל-XML שבור."""
    monkeypatch.setattr(wa, "_webapp_base_url", lambda: "https://example.test/a&b")

    body = _get(wa, "/sitemap.xml").get_data(as_text=True)

    assert "a&amp;b" in body
    locs = [el.text for el in ET.fromstring(body).iter(f"{{{SITEMAP_NS}}}loc")]
    assert all(loc.startswith("https://example.test/a&b/") for loc in locs), locs
    # גם ``image:loc`` של צילומי הגלריה (``tests/test_gallery_page.py``) עובר אותו escaping
    image_locs = [el.text for el in ET.fromstring(body).iter(f"{{{IMAGE_NS}}}loc")]
    assert image_locs and all(loc.startswith("https://example.test/a&b/static/") for loc in image_locs), image_locs


# ---------------------------------------------------------------------------
# סרגל ה-MD — אייקונים ושמות ההתראות בעורך הציבורי (נובמבר 2026)
# ---------------------------------------------------------------------------

#: כפתור בסרגל: המפתח (``data-md-insert`` / ``data-md-action``), האייקון והשם.
TOOLBAR_ITEM = re.compile(
    r'data-md-(?:insert|action)="([\w:-]+)"[^>]*>\s*<span class="item-icon">([^<]+)</span>\s*'
    r'<span class="item-label">([^<]+)</span>'
)


def _toolbar_items(markup: str) -> dict[str, tuple[str, str]]:
    return {key: (icon, label.strip()) for key, icon, label in TOOLBAR_ITEM.findall(markup)}


def _alert_titles(items: dict[str, tuple[str, str]]) -> dict[str, str]:
    return {key.split(":", 1)[1]: label for key, (_, label) in items.items() if key.startswith("alert:")}


def test_the_public_alert_menu_uses_the_document_titles(wa, theme_available):
    """בעורך הציבורי שם כל התראה בתפריט הוא הכותרת שההתראה מקבלת במסמך — ``ADMONITION_TITLES`` ב-
    ``admonition-icons.js``. השמות כתובים גם בתבנית (המאקרו ``md_alert_buttons``), כי Jinja לא קורא את קובץ ה-JS;
    הבדיקה הזו היא מה שמונע מהשניים להיפרד. ומארקר והתראות באייקונים 🟰 ו-ℹ️."""
    from test_styled_export_containers_parity import _webapp_titles

    items = _toolbar_items(_get(wa).get_data(as_text=True))
    assert _alert_titles(items) == _webapp_titles(), items
    assert items["highlight"][0] == "🟰", items["highlight"]
    assert items["toggle-submenu"][0] == "ℹ️", items["toggle-submenu"]


def test_the_edit_page_menu_has_the_same_hebrew_alerts_and_its_own_icons(wa):
    """גם בתפריט "MD" של עמודי העריכה וההעלאה השמות בעברית, מאותו מקור (עד 27.12.2026 הם היו באנגלית). האייקונים 🎨
    ו-🔔 נשארו. ההתראות במגירה, שבתבנית היא סגורה ו-``inert``: Tab לא נכנס אליה עוד לפני שהסקריפט רץ."""
    from test_styled_export_containers_parity import _webapp_titles

    template = (
        '{% from "components/editor_components.html" import markdown_toolbar %}'
        "{{ markdown_toolbar() }}"
    )
    with wa.app.test_request_context("/"):
        markup = wa.app.jinja_env.from_string(template).render()
    items = _toolbar_items(markup)
    assert _alert_titles(items) == _webapp_titles(), items
    assert items["highlight"][0] == "🎨", items["highlight"]
    assert items["open-sheet"] == ("🔔", "התראות"), items["open-sheet"]
    assert re.search(r'<div class="md-toolbar-sheet"[^>]*\binert>', markup)
    assert "md-toolbar-submenu" not in markup, "תפריט המשנה שנפתח לצד התפריט הוא רק של העורך הציבורי"


def _scripts(markup: str) -> list[str]:
    """שמות הסקריפטים של האתר, לפי הסדר שבו הם מופיעים."""
    return re.findall(r'<script[^>]*\bsrc="[^"]*/static/js/([^"?]+)', markup)


def test_the_direction_rule_loads_once_and_before_the_editor(wa, theme_available):
    """העורך מחליט לפי ``rtl-code.js`` אילו בלוקי קוד מימין, ונבנה מ-``markdown-editor.js`` בלי לחכות לסקריפטים של התצוגה.
    כולם ``defer``, ולכן הסדר בעמוד הוא סדר ההרצה. הבאנדל שמתעכב נבדק בדפדפן, ב-``tests/test_markdown_editor_browser.py``."""
    markup = _get(wa).get_data(as_text=True)
    scripts = _scripts(markup)
    assert scripts.count("utils/rtl-code.js") == 1, scripts
    order = [scripts.index(name) for name in ("utils/rtl-code.js", "markdown-editor.js", "live-preview.js")]
    assert order == sorted(order), scripts
    for name in ("utils/rtl-code.js", "markdown-editor.js"):
        tag = re.search(rf'<script[^>]*/static/js/{re.escape(name)}[^>]*>', markup).group(0)
        assert "defer" in tag and "?v=" in tag, tag


#: שלושת עמודי העורך: התצוגה בהם יכולה להיות מוסתרת או כבויה, והמנוע שלה נטען לפי צורך.
EDITOR_PAGES = ("markdown_editor.html", "edit_file.html", "upload.html")


def test_the_preview_is_already_on_in_the_html(wa, theme_available):
    """המחלקות שהבקר מוסיף כשהתצוגה נדלקת כתובות כבר בתבנית. אחרת הסרגל והלשוניות מופיעים רק כשהסקריפט רץ, והעורך קופץ."""
    html = wa.app.test_client().get("/markdown-editor").get_data(as_text=True)
    classes = re.search(r'<div id="livePreviewRoot" class="([^"]*)"', html).group(1).split()
    source = (Path(wa.__file__).parent / "static" / "js" / "live-preview.js").read_text(encoding="utf-8")
    assert "classList.add('is-active')" in source and "classList.toggle('preview-enabled', allowed)" in source
    assert {"split-view", "preview-enabled", "is-active"} <= set(classes), classes


def test_the_page_does_not_carry_the_preview_engine_or_mermaid(wa, theme_available):
    """שני הקבצים הכבדים נטענים מהדפדפן, כשהתצוגה מוצגת וכשיש תרשים (``markdown-deps.js``). מתי — נבדק ב-
    ``tests/test_editor_on_demand_browser.py``; כאן, שהם לא חוזרים לעמוד כתגיות."""
    markup = _get(wa).get_data(as_text=True)
    scripts = _scripts(markup)
    assert "markdown-deps.js" in scripts and "live-preview.js" in scripts, scripts
    assert not {"md_preview.bundle.js", "mermaid.bundle.js"} & set(scripts), scripts
    assert "md_preview.bundle.js" not in markup and "mermaid.bundle.js" not in markup


def test_the_engine_tag_is_left_out_only_where_the_page_asks_for_it(wa):
    """עמוד הקובץ ועמוד קישור השיתוף צריכים את המנוע מיד, ומקבלים את התגית מאותו partial."""
    with wa.app.test_request_context("/"):
        partial = wa.app.jinja_env.get_template("_live_preview_scripts.html")
        eager = _scripts(partial.render())
        on_demand = _scripts(partial.render(preview_engine_on_demand=True))
    assert [name for name in eager if name not in on_demand] == ["md_preview.bundle.js"], (eager, on_demand)
    assert "markdown-deps.js" in on_demand

    asks = re.compile(r'\{% set preview_engine_on_demand = true %\}\s*\{% include "_live_preview_scripts.html" %\}')
    templates = Path(wa.__file__).parent / "templates"
    including = {p.name: p.read_text(encoding="utf-8") for p in templates.rglob("*.html")
                 if '{% include "_live_preview_scripts.html" %}' in p.read_text(encoding="utf-8")}
    assert {name for name, text in including.items() if asks.search(text)} == set(EDITOR_PAGES), sorted(including)


def test_a_page_that_did_not_load_the_direction_rule_gets_it_with_the_preview(wa):
    """שאר העמודים שכוללים את הסקריפטים של התצוגה החיה (העריכה, ההעלאה, הייצוא) לא טוענים אותו בעצמם."""
    with wa.app.test_request_context("/"):
        scripts = _scripts(wa.app.jinja_env.get_template("_live_preview_scripts.html").render())
    assert scripts.count("utils/rtl-code.js") == 1, scripts
    assert scripts.index("utils/rtl-code.js") < scripts.index("live-preview.js"), scripts
