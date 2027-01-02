"""עמוד הבית (``/``): מה השרת שולח לכל מבקר, ומה כבר לא מופיע בו.

- **הפתקים.** הטקסט של כולם נמצא בתשובה של השרת, בלי להריץ JavaScript, לגולש ולמחובר — ומושווה ל-``content.mjs``, המקור שלו. שה-HTML נבנה מהמקור הזה ולא מגרסה קודמת נבדק ב-``tests/static-bundles-fresh.test.js``, ומה שהדפדפן עושה איתו ב-``tests/test_home_page_browser.py``.
- **הכפתורים.** מבקר שלא התחבר מקבל את ההתחברות ואת הבוט. למי שמחובר אין כפתורים, כי הם בסרגל העליון. הקישורים נגזרים מה-HTML שנוצר, בתוך האזור שמסומן ב-``data-testid`` של המצב שרונדר.
- **בלי סטטיסטיקות.** הן ירדו מהעמוד, וגם הקוד שחישב אותן בכל כניסה: ה-route לא קורא ל-``fetch_external_uptime``, והעמוד לא מושך את ``/api/public_stats`` ואת ``/api/uptime``. שני ה-API עצמם נשארו.
- **הקרדיט למפתח** עבר מהמסך לנתונים המובנים: ``author`` ב-JSON-LD.
- **התצוגה המקדימה של הקישור** (וואטסאפ, טלגרם, לינקדאין): מה שמשותף לכל עמוד עם תמונה — התגיות, התמונה והתקרות של וואטסאפ — ב-``tests/_link_preview.py``; כאן מה שייחודי לעמוד הבית: הכותרת עם RLM, התיאור והכתובת.

הקישור למדיניות הפרטיות בתחתית העמוד נבדק ב-``tests/test_privacy_page.py``.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from _link_preview import check_preview_image, is_absolute_http_url, read_preview_tags

pytest.importorskip("flask")

_RLM = "\u200f"
REPO = Path(__file__).resolve().parent.parent
#: המקור של הטקסט של הפתקים
CONTENT = REPO / "webapp" / "static_build" / "home-notes" / "content.mjs"


#: תגיות בלי תגית סגירה ב-HTML — הן אינן פותחות רמה, ובלעדיהן ספירת העומק לא הייתה חוזרת לאפס
_VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class _ActionLinks(HTMLParser):
    """ה-``href`` של כל ``<a>`` בתוך האלמנט שה-``data-testid`` שלו נמסר — כמו שהמבקר רואה ולוחץ."""

    def __init__(self, testid: str) -> None:
        super().__init__()
        self._testid = testid
        self._depth = 0
        self.found = False
        self.hrefs: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self._depth:
            if tag == "a":
                self.hrefs.append(attrs.get("href") or "")
            if tag not in _VOID_TAGS:
                self._depth += 1
        elif attrs.get("data-testid") == self._testid:
            self.found = True
            self._depth = 1

    def handle_startendtag(self, tag, attrs):
        # ``<x />`` נסגרת בעצמה, ולכן אינה פותחת רמה
        if self._depth and tag == "a":
            self.hrefs.append(dict(attrs).get("href") or "")

    def handle_endtag(self, tag):
        if self._depth and tag not in _VOID_TAGS:
            self._depth -= 1


def _actions(html: str, testid: str) -> _ActionLinks:
    parser = _ActionLinks(testid)
    parser.feed(html)
    return parser


def _client():
    from webapp import app as webapp_app

    return webapp_app.app.test_client()


def _home_html(client) -> str:
    resp = client.get("/")
    assert resp.status_code == 200, resp.status_code
    return resp.get_data(as_text=True)


def test_guest_gets_login_and_bot_in_the_last_row_before_the_footer():
    """הכפתורים אחרי כל הפתקים ולפני הקישורים שבתחתית (הכרעת אמיר, 2.1.2027)."""
    from webapp import app as webapp_app

    html = _home_html(_client())

    guest = _actions(html, "home-actions-guest")
    assert guest.found
    assert guest.hrefs == ["/login", f"https://t.me/{webapp_app.BOT_USERNAME_CLEAN}"]
    last_note, footer = html.rindex("data-note="), html.index('<footer class="legal-footer">')
    assert last_note < html.index('data-testid="home-actions-guest"') < footer
    assert not _actions(html, "home-actions-member").found


@pytest.fixture
def member_client(monkeypatch):
    from webapp import app as webapp_app

    monkeypatch.setitem(webapp_app.app.config, "SECRET_KEY", "home-page-tests")
    client = _client()
    with client.session_transaction() as sess:
        sess["user_id"] = 42
        sess["user_data"] = {"id": 42, "first_name": "Dana"}
    return client


def test_member_gets_the_same_page_without_the_buttons(member_client):
    """הדשבורד והקבצים נמצאים בסרגל העליון, ולכן אין כפתורים ואין ברכה (הכרעת אמיר, 2.1.2027)."""
    html = _home_html(member_client)

    assert not _actions(html, "home-actions-guest").found
    assert not _actions(html, "home-actions-member").found
    assert "שלום Dana" not in html
    assert _HomeNotes.of(html).notes == _HomeNotes.of(_home_html(_client())).notes


class _HomeNotes(HTMLParser):
    """הטקסט של כל פתק (``data-note``), והכותרות שעל הלוח (``homeBoard``) לפי הסדר. ``h1_count`` — בכל העמוד."""

    def __init__(self) -> None:
        super().__init__()
        self.notes: dict[str, str] = {}
        self.headings: list[tuple[str, str]] = []
        self.h1_count = 0
        self._note: str | None = None
        self._depth = 0
        self._board = 0
        self._heading: str | None = None
        #: לכל תיבת סימון: האם היא מגיעה כבויה, והשם שלה לקורא מסך.
        self.task_boxes: list[tuple[bool, str | None]] = []

    @classmethod
    def of(cls, html: str) -> "_HomeNotes":
        parser = cls()
        parser.feed(html)
        return parser

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.h1_count += tag == "h1"
        if self._note and tag == "input" and attrs.get("type") == "checkbox":
            self.task_boxes.append(("disabled" in attrs, attrs.get("aria-label")))
        if attrs.get("id") == "homeBoard":
            self._board = 1
        elif self._board and tag not in _VOID_TAGS:
            self._board += 1
        if "data-note" in attrs:
            self._note, self._depth = attrs["data-note"], 1
            self.notes[self._note] = ""
        elif self._note and tag not in _VOID_TAGS:
            self._depth += 1
        if self._board and tag in ("h1", "h2", "h3"):
            self._heading = tag
            self.headings.append((tag, ""))

    def handle_endtag(self, tag):
        if self._board and tag not in _VOID_TAGS:
            self._board -= 1
        if self._note and tag not in _VOID_TAGS:
            self._depth -= 1
            if not self._depth:
                self._note = None
        if tag == self._heading:
            self._heading = None

    def handle_data(self, data):
        if self._note:
            self.notes[self._note] += data
        if self._heading:
            tag, text = self.headings[-1]
            self.headings[-1] = (tag, text + data)


def _source_notes() -> dict[str, str]:
    """``content.mjs``: המזהה והטקסט של כל פתק. בטקסט של JavaScript רק הגרש ההפוך והלוכסן כתובים עם לוכסן לפניהם."""
    source = CONTENT.read_text(encoding="utf-8")
    notes = re.findall(r"id: '(\w+)'.*?text: `((?:[^`\\]|\\.)*)`", source, re.S)
    return {note_id: re.sub(r"\\(.)", r"\1", text) for note_id, text in notes}


def _letters(text: str) -> str:
    """רק אותיות וספרות: סימני ה-Markdown לא מוצגים, ורווחים ופיסוק לא עוזרים להשוות."""
    return re.sub(r"[\W_]+", "", text)


@pytest.mark.parametrize("visitor", ["guest", "member"])
def test_every_line_of_every_note_is_in_the_response(visitor, request):
    """גוגל ומנועי AI קוראים את הפתקים בלי להריץ JavaScript. **כל שורה בטקסט המקורי**, ולא רק הכותרות."""
    client = _client() if visitor == "guest" else request.getfixturevalue("member_client")
    shown = _HomeNotes.of(_home_html(client)).notes
    source = _source_notes()

    assert len(source) == 13 and set(shown) == set(source)
    for note_id, text in source.items():
        # מה שלא מוצג כטקסט: סוג התיבה, הסימון של משימה, והכתובת של קישור
        lines = re.sub(r"^(?:::: ?[a-z]*|- \[[ x]\])|(?<=\])\([^)]*\)", "", text, flags=re.M).split("\n")
        letters = [_letters(line) for line in lines if _letters(line)]
        assert letters, note_id
        missing = [line for line in letters if line not in _letters(shown[note_id])]
        assert missing == [], (note_id, missing)


def test_the_tasks_arrive_turned_off_and_named():
    """בלי JavaScript אין מי שישמור סימון, ולכן התיבות כבויות עד שהסקריפט מדליק אותן (``wakeTasks`` ב-``page.mjs``). ולכל תיבה שם לקורא מסך: הטקסט שלה יושב לידה ולא בתוך ``label``."""
    boxes = _HomeNotes.of(_home_html(_client())).task_boxes
    tasks = re.findall(r"^- \[[ x]\] (.+)$", "\n".join(_source_notes().values()), re.M)
    assert boxes and boxes == [(True, task) for task in tasks], boxes


def test_the_headings_of_the_page_are_real_and_in_order():
    """``h1`` אחד, השם של המוצר; שתי כותרות על הלוח; וכל כותרת של פתק ``h3`` מתחתיהן."""
    page = _HomeNotes.of(_home_html(_client()))
    headings = page.headings
    assert headings[0] == ("h1", "CodeKeeper") and page.h1_count == 1
    assert [text for tag, text in headings if tag == "h2"] == ["הסשן נגמר. החוט נמשך.", "מה עוד יש בפנים"]
    levels = [tag for tag, _ in headings]
    assert levels.index("h3") > levels.index("h2") and levels.count("h3") == sum(
        len(re.findall(r"^#{1,3} ", text, re.M)) for note_id, text in _source_notes().items() if note_id != "hero")


def test_the_page_loads_its_own_bundle_and_not_the_notes_of_the_boards():
    """``sticky-notes.js`` מנהל פתקים מול השרת, וכאן אין שרת. הקבצים של הפתקים נכנסים לבאנדל, ולכן אינם נטענים גם לבד."""
    html = _home_html(_client())
    loaded = re.findall(r'(?:src|href)="/static/((?:js|css)/[^"?]+)(\?v=[^"]+)?"', html)
    ours = {name: version for name, version in loaded}
    assert ours["js/home_notes.bundle.js"] and ours["css/home_notes.bundle.css"]
    names = [name for name, _ in loaded]
    assert not {"js/sticky-notes.js", "js/sticky-md-render.js", "js/utils/note-paper.js", "css/sticky-notes.css"} & set(names), names
    assert names.count("js/home_notes.bundle.js") == 1


def test_the_page_neither_computes_nor_fetches_stats(monkeypatch):
    """הדמה **סופרת** קריאות ולא זורקת: הקוד הישן עטף את הקריאה ב-``except Exception``, ודמה שזורקת הייתה נבלעת שם והטסט היה עובר גם עליו."""
    from webapp import app as webapp_app

    calls: list[int] = []
    monkeypatch.setattr(webapp_app, "fetch_external_uptime", lambda: calls.append(1))

    html = _home_html(_client())

    assert calls == []
    assert "/api/public_stats" not in html
    assert "/api/uptime" not in html


def _structured_data(html: str) -> dict:
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert len(blocks) == 1, blocks
    return json.loads(blocks[0])


def test_structured_data_names_the_author():
    html = _home_html(_client())
    data = _structured_data(html)

    assert data["@context"] == "https://schema.org"
    assert data["@type"] == "WebApplication"
    assert data["name"] == "CodeKeeper"
    assert data["author"] == {"@type": "Person", "name": "אמיר בירון", "url": "https://amirbiron.com"}
    # התיאור הוא אותו משפט שכתוב בפתק הפתיחה. הוא כתוב בשני מקומות — ``home_tagline`` בתבנית, ו-``content.mjs`` — ולכן מושווה כאן
    assert data["description"] and data["description"] in _HomeNotes.of(html).notes["hero"]


def test_structured_data_says_which_codekeeper_this_is():
    """יש עוד מוצרים בשם הזה. הרשימה מושווית במדויק: ל-``sameAs`` נכנס רק עמוד שמזהה את המוצר בלי ספק, ולא כל קישור שקשור לפרויקט (https://schema.org/sameAs)."""
    html = _home_html(_client())
    data = _structured_data(html)

    canonical = re.findall(r'<link rel="canonical" href="([^"]+)">', html)
    assert [data["url"]] == canonical and is_absolute_http_url(data["url"]), (data["url"], canonical)
    assert data["sameAs"] == [
        "https://github.com/amirbiron/CodeBot",
        "https://glama.ai/mcp/servers/amirbiron/CodeBot",
    ]


def test_link_preview_tags_point_to_absolute_urls_and_a_servable_image():
    """מה שוואטסאפ וטלגרם צריכים כדי להציג תמונה, כותרת ותיאור לקישור לעמוד הבית.

    הכללים של כל עמוד עם תמונה — כל תגית פעם אחת ובתחילת ה-HTML, ותמונה שעונה בכתובת מלאה, בגודל ובסוג שהתגיות מצהירות ובתקרות של וואטסאפ — ב-``tests/_link_preview.py``. כאן מה שייחודי לעמוד הבית:

    - ``og:title`` הוא ה-``<title>`` עם RLM בתחילתו, ו-``<title>`` עצמו בלי (ההסבר בהערה שב-``extra_head`` של ``index.html``).
    - ``og:description`` הוא המשפט שבראש העמוד ובנתונים המובנים.
    - ``og:url`` הוא ``/`` בכתובת מלאה.
    """
    client = _client()
    resp = client.get("/")
    assert resp.status_code == 200, resp.status_code
    page = resp.get_data(as_text=True)
    tags = read_preview_tags(resp.get_data())

    title = html_lib.unescape(re.search(r"<title>(.*?)</title>", page, re.S).group(1))
    assert not title.startswith(_RLM)
    assert tags["og:title"] == _RLM + title, (tags["og:title"], title)

    ld_json = _structured_data(page)
    # התיאור פותח בעברית, ולכן בלי RLM
    assert tags["og:description"] == tags["description"] == ld_json["description"]

    assert is_absolute_http_url(tags["og:url"]), tags["og:url"]
    og_url = urlsplit(tags["og:url"])
    assert og_url.path == "/" and not og_url.query, tags["og:url"]

    check_preview_image(client, tags)
