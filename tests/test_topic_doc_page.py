"""עמוד השיטה (``/topic-doc``) — מה שהשרת מגיש למבקר בלי סשן, הקישורים בינו לבין ``/explore``, והעובדות שבקובץ להורדה.

הכתובת הקנונית ו-``og:url`` נבדקות מעצמן על כל עמוד ב-``SITEMAP_ENDPOINTS`` (``tests/test_legacy_host_redirect.py``). הדרך להוסיף מחבר ב-Claude.ai מוצמדת עם שאר המקומות שמסבירים אותה, ב-``tests/test_settings_ai_connect.py``. מה שמשותף לעמודים העצמאיים ב-``tests/_standalone_page.py``, ההתנהגות בדפדפן ב-``tests/test_topic_doc_page_browser.py``, והרקע ב-``docs/webapp/topic-doc-page.rst``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from _link_preview import read_preview_tags, reads_from_right_to_left
from _standalone_page import (
    FOOTER_PAGES,
    VISITORS,
    check_exempt_from_the_default_rate_limit,
    check_in_the_sitemap,
    check_link_preview,
    check_no_database,
    check_one_strict_csp,
    follow_footer_link,
    get,
    parse,
)
from _webapp_import_probe import NOT_THE_SERVER, import_webapp_as

pytest.importorskip("flask")

REPO_ROOT = Path(__file__).resolve().parents[1]
#: הקובץ שמורידים מסוף העמוד ומסוף ``/explore``
METHOD_FILE = REPO_ROOT / "webapp" / "static" / "downloads" / "topic-doc-method.md"

#: הכותרת שבעמוד, שמצוירת גם על תמונת השיתוף
HEADLINE = "איך גורמים לסוכן לזכור את מה שכבר למד"
#: הכותרת לתוצאות החיפוש
SEARCH_TITLE = "איך גורמים לסוכן AI לזכור בין סשנים? שיטת מסמך הנושא"
EXPLORE_HEADLINE = "הסשן נגמר.הידע נשאר."
DOWNLOAD = "להורדת קובץ md"


@pytest.fixture
def wa():
    import webapp.app as webapp_app

    return webapp_app


@pytest.fixture(scope="module")
def method() -> str:
    return METHOD_FILE.read_text(encoding="utf-8")


def test_the_page_answers_without_login(wa):
    resp = get(wa, "/topic-doc")

    assert resp.status_code == 200, resp.status_code
    assert resp.mimetype == "text/html"
    assert HEADLINE in parse(resp).visible


@pytest.mark.parametrize("kind", VISITORS)
def test_the_request_never_touches_the_database(wa, monkeypatch, kind):
    assets = ("css/topic-doc.css", "js/topic-doc.js", "downloads/topic-doc-method.md")
    check_no_database(wa, monkeypatch, "/topic-doc", kind, assets)


def test_the_page_is_exempt_from_the_default_rate_limit(wa):
    check_exempt_from_the_default_rate_limit(wa, "topic_doc")


def test_the_page_is_in_the_sitemap(wa):
    check_in_the_sitemap(wa, "/topic-doc")


def test_the_page_sends_one_strict_csp_and_needs_nothing_it_forbids(wa):
    check_one_strict_csp(wa, "/topic-doc")


def test_link_preview_and_structured_data(wa):
    check_link_preview(wa, "/topic-doc", title=HEADLINE, image="og/topic-doc.jpg")


def test_search_engines_get_their_own_title_and_the_page_keeps_its_headline(wa):
    """התגיות עצמן, ולא ``visible``: הוא אוסף גם את ``<title>`` וגם את ``<h1>``, ולכן לא אומר מאיפה הטקסט הגיע."""
    resp = get(wa, "/topic-doc")
    found = re.findall(r"<(title|h1)\b[^>]*>(.*?)</\1>", resp.get_data(as_text=True), re.S)

    assert found == [("title", SEARCH_TITLE), ("h1", HEADLINE)]
    assert json.loads("".join(parse(resp).ld_json))["name"] == SEARCH_TITLE


@pytest.mark.parametrize("key", ["og:title", "og:description"])
def test_the_preview_lines_read_from_right_to_left(wa, key):
    text = read_preview_tags(get(wa, "/topic-doc").get_data())[key]

    assert reads_from_right_to_left(text), text


# ---------------------------------------------------------------------------
# הקישורים וההורדה
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("page", FOOTER_PAGES)
def test_public_pages_link_to_the_page_after_the_about_page(wa, page):
    assert HEADLINE in follow_footer_link(wa, page, "שיטת התיעוד").visible

    texts = [text for _href, text in parse(get(wa, page)).links]
    at = texts.index("שיטת התיעוד")
    assert texts[at - 1 : at + 2] == ["אודות", "שיטת התיעוד", "Privacy Policy"]


@pytest.mark.parametrize(("page", "headline"), [("/topic-doc", EXPLORE_HEADLINE), ("/explore", HEADLINE)])
def test_each_of_the_two_pages_leads_to_the_other(wa, page, headline):
    assert headline in follow_footer_link(wa, page, "עוד על השיטה").visible


def test_both_pages_offer_the_same_file(wa):
    links = [
        [href for href, text in parse(get(wa, page)).links if text == DOWNLOAD] for page in ("/topic-doc", "/explore")
    ]
    assert len(links[0]) == 1 and links[0] == links[1], links
    # ``?v=`` כמו בכל קובץ סטטי: בלעדיו הדפדפן היה שומר את הקובץ הישן לזמן ארוך (``SEND_FILE_MAX_AGE_DEFAULT``)
    assert urlsplit(links[0][0]).query == f"v={wa._STATIC_VERSION}"

    with wa.app.test_client().get(links[0][0]) as resp:
        assert resp.status_code == 200, resp.status_code
        assert resp.content_type == "text/markdown; charset=utf-8"
        assert resp.get_data() == METHOD_FILE.read_bytes()


def test_the_file_type_does_not_depend_on_the_server_the_app_runs_on():
    """תהליך נפרד שבו ``mimetypes`` לא מכיר ``.md``, כמו Python 3.11 על שרת בלי ``mime.types``. בתהליך של הבדיקות הטבלה כבר נטענה, והאפליקציה כבר רשמה את הסוג."""
    proc = import_webapp_as(
        NOT_THE_SERVER["script"],
        before=(
            "import mimetypes\n"
            "mimetypes.knownfiles = []\n"
            "mimetypes.init()\n"
            "mimetypes.types_map.pop('.md', None)\n"
            "assert mimetypes.guess_type('a.md') == (None, None)"
        ),
        after=(
            f"with webapp.app.app.test_client().get('/static/downloads/{METHOD_FILE.name}') as resp:\n"
            "    print('TYPE=' + resp.content_type)"
        ),
    )

    assert re.findall(r"^TYPE=(.*)$", proc.stdout, flags=re.M) == ["text/markdown; charset=utf-8"], proc.stderr[-2000:]


# ---------------------------------------------------------------------------
# העובדות שבקובץ. מי שהוריד אותו לא מקבל עדכון, ולכן שינוי בקוד צריך להיתפס כאן (``bugbot-rules/prose-restates-code-fact.md``)
# ---------------------------------------------------------------------------


def test_the_server_address_in_the_file(method):
    from mcp_server.public_url import MCP_ENDPOINT_PATH
    from test_settings_ai_connect import PRIMER_HOOK_DEFAULT_HOST

    assert set(re.findall(r"https://[\w.-]+\.onrender\.com\S*", method)) == {
        f"https://{PRIMER_HOOK_DEFAULT_HOST}{MCP_ENDPOINT_PATH}"
    }


@pytest.mark.asyncio
async def test_the_bot_command_in_the_file_gives_write_access(monkeypatch, method):
    """השיטה נשענת על כתיבה. הארגומנטים נקראים מהקובץ ומורצים בפקודה האמיתית, ושם הפקודה נבדק מול הרישום שלה בבוט."""
    from test_connect_claude_command import _run

    commands = re.findall(r"`/(connect_\w+)([^`]*)`", method)
    assert [name for name, _args in commands] == ["connect_claude"]
    main_source = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
    assert 'CommandHandler("connect_claude", connect_claude_command)' in main_source

    _message, facade = await _run(monkeypatch, commands[0][1].split())
    assert facade.scopes == ("read", "write")


@pytest.mark.parametrize(("scopes", "label"), [("read write", "לקריאה ולכתיבה"), ("read", "לקריאה בלבד")])
def test_the_consent_screen_says_what_the_file_quotes(method, scopes, label):
    pytest.importorskip("mcp")
    from mcp_server.oauth_routes import _consent_html

    assert f'"{label}"' in method
    assert f"<b>{label}</b>" in _consent_html("t", "1", "2", "s", client_name="Claude", scopes=scopes)


def test_the_links_to_this_site_open_what_the_file_says(monkeypatch, wa, method):
    """הנתיבים קיימים, והעוגן ושני השמות שהקובץ שולח אליהם נמצאים בעמוד ההגדרות."""
    from test_settings_ai_connect import BASE, _render

    links = {urlsplit(url) for url in re.findall(r"https://codekeeper\.dev[^\s)]*", method)}
    adapter = wa.app.url_map.bind("codekeeper.dev", url_scheme="https")
    endpoints = {link.path: adapter.match(link.path)[0] for link in links}
    assert set(endpoints) == {"/settings", "/topic-doc"} and endpoints["/topic-doc"] == "topic_doc", endpoints
    assert {link.fragment for link in links if link.fragment} == {"ai-connect"}

    settings = _render(monkeypatch, BASE)
    assert 'id="ai-connect"' in settings
    for name in ("הוראות לסוכן", "חיבור סוכן AI"):
        assert f'"{name}"' in method and name in settings, name


def test_the_gemini_steps_name_the_same_menus_as_the_settings_page(monkeypatch, method):
    from test_settings_ai_connect import BASE, _render

    steps = method.split("### Gemini\n", 1)[1].split("###", 1)[0]
    panel = _render(monkeypatch, BASE).split('id="ai-connect-panel-gemini"', 1)[1].split("</ol>", 1)[0]
    names = re.findall(r'"([^"]+)"', steps)
    assert len(names) == 3, names
    assert [name for name in names if name not in panel] == []


def _in_and_out(text: str) -> tuple[int, int]:
    """כמה שורות יש בכל עמודה של הטבלה "נכנס / לא נכנס"."""
    lines = text.split("| נכנס | לא נכנס |\n", 1)[1].splitlines()[1:]
    table = lines[: next(i for i, line in enumerate(lines) if not line.startswith("|"))]
    cells = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in table]
    assert all(len(row) == 2 for row in cells), cells
    return sum(bool(goes_in) for goes_in, _ in cells), sum(bool(stays_out) for _, stays_out in cells)


@pytest.mark.parametrize("path", ["README.md", "services/advisor_knowledge/codekeeper.md"])
def test_the_table_of_what_goes_in_did_not_grow_in_one_place_only(method, path):
    """אותה טבלה יושבת בשלושה מקומות, בניסוח שונה בכוונה, ולכן לא משווים מילים. כלל שנוסף או הוסר רק באחד מהם נתפס כאן."""
    assert _in_and_out(method) == _in_and_out((REPO_ROOT / path).read_text(encoding="utf-8"))
