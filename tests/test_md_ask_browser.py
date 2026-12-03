""""שאל את המסמך" בכרומיום אמיתי — העמוד האמיתי של ``/md/<id>``, הראוט האמיתי, ומודל מדומה.

**איך העמוד מוגש.** הוובאפ האמיתי מול מסד מדומה (``tests/_fake_mongo.py``), עם משתמש פרימיום מחובר ב-``test_client``:
כל בקשה של הדפדפן לאתר הבדיקה עוברת ל-``test_client`` — העמוד (``md_preview``, עם ה-CSP שלו), הסטטיקה, והשאלה
(``api_file_ask``). בקשה לאתר אחר נחסמת. **המודל מדומה, אבל קורא את המסמך כמו מודל אמיתי:** הוא מקבל את המסמך הממוספר
שהשרת בנה, ומחזיר את המספר שמופיע ליד השורה שמכילה סימן (``MARK-...``) — כך כל בדיקה כאן היא גם בדיקה שהמספור של השרת
נוחת על הבלוק הנכון בתצוגה.

**מה נבדק** — הרשימה של "בדיקות שחייבות להיות" בתוכנית: מספור מול התצוגה (``\\r\\n``, U+2028, עוגן מפורש, טבלה,
בלוק קוד); המסגרות — כמה מקומות והפעיל בולט, פריט ברשימה ושורה בטבלה, פריט עם תת-רשימה, בלוק קוד, בלוק מתקפל, תוכן
שמשנה גובה אחרי הרינדור מעל המקום ומתחתיו, דיאגרמת Mermaid אמיתית שמצוירת אחרי התשובה, מקום על שורה ריקה, שהטקסט לא זז; הציטוט — שחוצה ``<code>`` ו-``<strong>`` ושומר על הגופן
והמשקל, ציטוט עם תו שונה, ודפדפן בלי ``CSS.highlights``; והממשק — Enter מילולי, תשובה ישנה, ✕, "מחפש", והודעות.
השרת לבד — ``tests/test_file_ask_service.py``. התרגום של שורות עוגן ב-node — ``tests/md-ask.test.js``.

מדולג כשאין Chromium.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from bson import ObjectId  # noqa: E402
from openai.types.chat import ChatCompletion  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

# ‏``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import poll  # noqa: E402
from _fake_mongo import FakeDB  # noqa: E402

HOST = "ck.test"
ORIGIN = f"https://{HOST}"
PREMIUM = 2

#: המסמך: כל סימן ``MARK-...`` הוא שורה אחת במקור, ובלוק אחד בתצוגה. בראשו ``\r\n`` ושורה שכולה עוגן — התצוגה מסירה
#: אותה לפני הרינדור, ולכן מספרי השורות של הבלוקים שאחריה זזים (``md-ask.js``, ``lineMapFor``).
DOCUMENT = (
    "# מסמך בדיקה\r\n"
    "\r\n"
    '<a id="anchor-one"></a>\r\n'
    "## סעיף עם עוגן\r\n"
    "\r\n"
    "פסקה רגילה MARK-PARA עם טקסט.\r\n"
    "\n"
    "- פריט עליון MARK-ITEM\n"
    "  - תת פריט MARK-SUB\n"
    "- פריט שני\n"
    "\n"
    "| עמודה | ערך |\n"
    "|---|---|\n"
    "| שורה | MARK-ROW |\n"
    "| אחרת | ערך |\n"
    "\n"
    "```python\n"
    "x = 1  # MARK-CODE\n"
    "y = 2\n"
    "```\n"
    "\n"
    "::: details פרטים נסתרים\n"
    "תוכן מוסתר MARK-HIDDEN\n"
    ":::\n"
    "\n"
    "שורה\u2028עם מפריד MARK-SEP\n"
    "\n"
    "פסקה אחרי MARK-AFTER\n"
    "\n"
    "> ציטוט MARK-QUOTE\n"
    "\n"
    "משפט ראשון בפסקה. המשפט עם **הדגשה** ו-`קוד_עם_קו` MARK-INLINE שחוצה. משפט אחרון.\n"
    "\n"
    "An English paragraph MARK-LTR in left to right.\n"
)

#: הציטוט שחוצה ``<strong>`` ו-``<code>``, כמו שהמודל מעתיק אותו — עם סימני המארקדאון.
INLINE_QUOTE = "המשפט עם **הדגשה** ו-`קוד_עם_קו` MARK-INLINE שחוצה."
INLINE_SHOWN = "המשפט עם הדגשה ו-קוד_עם_קו MARK-INLINE שחוצה."


def _completion(content: str) -> ChatCompletion:
    return ChatCompletion.model_validate({
        "id": "c1", "object": "chat.completion", "created": 0, "model": "ask-model",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
    })


def numbered_line(sent: str, needle: str) -> int:
    """המספר שליד השורה הראשונה שמכילה את ``needle`` במסמך הממוספר — מה שמודל אמיתי מעתיק."""
    document = sent.split("<document>\n", 1)[1].split("\n</document>", 1)[0]
    for line in document.split("\n"):
        number, _, text = line.partition(": ")
        if needle in text:
            return int(number)
    raise AssertionError(f"{needle!r} לא נמצא במסמך שנשלח")


class _Model:
    """``client_factory`` של השירות: ``answer(document)`` של הבדיקה קובע את התשובה."""

    def __init__(self, world):
        self.world = world

    def __call__(self, endpoint):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return None

    @property
    def chat(self):
        return self

    @property
    def completions(self):
        return self

    def create(self, **kwargs):
        sent = kwargs["messages"][1]["content"]
        self.world.sent.append(sent)
        return _completion(json.dumps(self.world.answer(sent)))


def locations(*specs):
    """תשובה של מודל: לכל סימן — הטווח של השורה שלו, ולפעמים ציטוט (``(סימן, ציטוט)``)."""
    def answer(sent):
        out = []
        for spec in specs:
            marker, quote = (spec, None) if isinstance(spec, str) else spec
            line = numbered_line(sent, marker)
            location = {"start": line, "end": line}
            if quote is not None:
                location["quote"] = quote
            out.append(location)
        return {"found": True, "locations": out}
    return answer


@pytest.fixture(scope="module")
def browser(chromium_executable):
    with sync_playwright() as pw:
        try:
            b = (
                pw.chromium.launch(executable_path=chromium_executable)
                if chromium_executable
                else pw.chromium.launch()
            )
        except Exception as exc:  # כשל חולף בהרמה, אחרי שהשער כבר אמר שיש דפדפן
            pytest.skip(f"Chromium לא עלה: {exc}")
        try:
            yield b
        finally:
            b.close()


@pytest.fixture
def site(monkeypatch, browser):
    import webapp.app as wa
    from services import file_ask_service as svc

    db = FakeDB()
    world = SimpleNamespace(answer=locations("MARK-PARA"), sent=[], asks=[], hold=False, held=[], errors=[])
    for name, value in {"FILE_ASK_API_KEY": "ask-key", "FILE_ASK_BASE_URL": "https://llm.example.test/v1/",
                        "FILE_ASK_MODEL": "ask-model"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PREMIUM_USER_IDS", str(PREMIUM))
    monkeypatch.setenv("ADMIN_USER_IDS", "1")
    monkeypatch.setattr(wa, "get_db", lambda: db)
    monkeypatch.setattr(svc, "_openai_client", _Model(world))
    monkeypatch.setattr(svc, "deadline_enforceable", lambda: True)
    monkeypatch.setattr(svc, "emit_event", lambda *args, **kwargs: None)
    monkeypatch.setitem(wa.app.config, "SECRET_KEY", "md-ask-browser")
    client = wa.app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = PREMIUM
        sess["user_data"] = {"id": PREMIUM}

    def handle(route):
        request = route.request
        url = urlsplit(request.url)
        if url.hostname != HOST:
            return route.abort()
        if request.method == "POST" and url.path.endswith("/ask"):
            world.asks.append(json.loads(request.post_data or "{}"))
            if world.hold:
                world.held.append(route)
                return None
        response = client.open(
            url.path + (f"?{url.query}" if url.query else ""), method=request.method, data=request.post_data_buffer,
            headers={"Content-Type": request.headers.get("content-type", ""),
                     "Accept": request.headers.get("accept", "")},
        )
        return route.fulfill(
            status=response.status_code, body=response.data,
            headers={k: v for k, v in response.headers.items()
                     if k.lower() in ("content-type", "content-security-policy")},
        )

    context = browser.new_context(viewport={"width": 1000, "height": 800}, device_scale_factor=2)
    context.route("**/*", handle)
    pages = []

    def open_page(text=DOCUMENT, *, init_script=None, ready=None):
        """``ready`` — תנאי ההמתנה במקום ``READY_JS`` ו-``STABLE_JS``, לבדיקה שהעמוד בה עוד לא סיים לרנדר."""
        file_id = ObjectId()
        db.code_snippets.insert_one({"_id": file_id, "user_id": PREMIUM, "file_name": "doc.md", "code": text,
                                     "programming_language": "markdown", "version": 1, "is_active": True})
        page = context.new_page()
        pages.append(page)
        page.on("pageerror", lambda exc: world.errors.append(str(exc)))
        page.add_init_script(RENDERED_FLAG_JS)
        if init_script:
            page.add_init_script(init_script)
        page.goto(f"{ORIGIN}/md/{file_id}")
        if ready is not None:
            poll(page, ready, "העמוד מוכן לבדיקה")
            return page
        poll(page, READY_JS, "העמוד רונדר והכפתור מוכן")
        poll(page, STABLE_JS, "הפריסה של המסמך התייצבה")
        return page

    world.open = open_page
    world.client = client
    world.svc = svc
    try:
        yield world
    finally:
        for page in pages:
            page.close()
        context.close()


#: ``md:rendered`` נשלח בסוף הרינדור (אחרי הדיאגרמות, הדגשת התחביר והבלוקים המתקפלים). הדגל נרשם לפני כל סקריפט בעמוד.
RENDERED_FLAG_JS = "document.addEventListener('md:rendered', () => { window.__mdRendered = true; });"

READY_JS = """() => window.__mdRendered === true
  && !!document.querySelector('#mdAskBtn:not([hidden])')
  && !!document.querySelector('#md-content [data-source-line]')
  && !!document.querySelector('#mdAskBtn svg')
  && document.fonts.status === 'loaded'"""

#: הפריסה יציבה: אותו מלבן לכל בלוק בשני פריימים רצופים, ואף אנימציה לא רצה בתוך המסמך — כמו ``CENTER_JS`` ב-
#: ``tests/_browser_harness.py``.
STABLE_JS = """async () => {
  const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
  const snap = () => [...document.querySelectorAll('#md-content [data-source-line]')]
    .map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].join(','); }).join('|');
  await frame();
  const before = snap();
  await frame();
  const moving = document.getAnimations().some((a) => a.playState === 'running' && a.effect && a.effect.target
    && document.getElementById('md-content').contains(a.effect.target));
  return !moving && snap() === before;
}"""

#: המצב של השאלה: המונה, שורת ההודעה, הכפתור, המסגרות (מלבן, פעילה, מוסתרת, סגנון) וההדגשות. המסגרות לפי סדר המקומות
#: בתשובה (``data-location``) — כל מסגרת יושבת בעוגן אחרי הבלוק של המקום שלה, ולכן הסדר שלהן במסמך הוא סדר המסמך.
STATE_JS = """() => {
  const count = document.getElementById('mdSearchCount');
  const status = document.getElementById('mdAskStatus');
  const button = document.getElementById('mdAskBtn');
  const frames = [...document.querySelectorAll('.md-ask-frame')].sort((a, b) =>
    Number(a.getAttribute('data-location')) - Number(b.getAttribute('data-location'))).map((f) => {
    const r = f.getBoundingClientRect();
    const cs = getComputedStyle(f);
    return {top: r.top, bottom: r.bottom, left: r.left, right: r.right, active: f.classList.contains('is-active'),
            hidden: f.hidden, width: parseFloat(cs.borderTopWidth), opacity: parseFloat(cs.opacity),
            color: cs.borderTopColor, style: cs.borderTopStyle};
  });
  const reg = (name) => (window.CSS && CSS.highlights && CSS.highlights.get(name))
    ? [...CSS.highlights.get(name)].map((r) => r.toString()) : [];
  return {
    count: count.textContent, thinking: count.classList.contains('is-thinking'),
    status: status.hidden ? '' : status.textContent,
    running: button.getAttribute('aria-disabled') === 'true',
    frames, active: reg('md-ask-quote-active'), others: reg('md-ask-quote'),
    literal: document.querySelectorAll('#md-content .md-highlight').length,
  };
}"""

#: המלבן של הבלוק שמכיל סימן — הבלוק העמוק ביותר עם ``data-source-line`` שמכיל אותו, ובלוק קוד ב-``<pre>``. ``own``:
#: פריט ברשימה נמדד רק עד תחילת הבלוק המסומן הראשון שבתוכו (התת-רשימה).
TARGET_JS = """([marker, own]) => {
  const els = [...document.querySelectorAll('#md-content [data-source-line]')].filter((e) => e.textContent.includes(marker));
  const deepest = els.filter((e) => !els.some((o) => o !== e && e.contains(o)));
  const el = own ? els.find((e) => e.tagName === 'LI' && e.firstChild.textContent.includes(marker)) : deepest[0];
  if (!el) return null;
  const target = (el.tagName === 'CODE' && el.parentElement.tagName === 'PRE') ? el.parentElement : el;
  const r = target.getBoundingClientRect();
  let bottom = r.bottom;
  if (own) { const inner = el.querySelector('[data-source-line]'); if (inner) bottom = inner.getBoundingClientRect().top; }
  const content = document.getElementById('md-content').getBoundingClientRect();
  return {tag: target.tagName, top: r.top, bottom, contentLeft: content.left, contentRight: content.right};
}"""


#: שורות בתוך בלוק קוד: מראש הטקסט של הסימן הראשון ועד תחתית הטקסט של האחרון — כל סימן הוא מילה בשורה אחרת של
#: הבלוק — וגם ה-``<pre>`` כולו, להשוואה. נמדד מהטקסט של הסימנים עצמם, ולא באותה דרך ש-``md-ask.js`` מודד שורות.
CODE_LINES_JS = """([first, last]) => {
  const rectOf = (marker) => {
    const walker = document.createTreeWalker(document.getElementById('md-content'), NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const at = node.data.indexOf(marker);
      if (at === -1 || !node.parentElement.closest('pre')) continue;
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + marker.length);
      return {rect: range.getBoundingClientRect(), pre: node.parentElement.closest('pre').getBoundingClientRect()};
    }
    return null;
  };
  const a = rectOf(first), b = rectOf(last);
  return {top: a.rect.top, bottom: b.rect.bottom, preTop: a.pre.top, preBottom: a.pre.bottom};
}"""


#: המסגרת הראשונה סביב הפסקה שמכילה סימן — אותו תנאי כמו ``encloses``, בדפדפן, כדי לדגום אותו עד שהמדידה מחדש קרתה.
FRAME_ON_JS = """([marker]) => {
  const frame = document.querySelector('.md-ask-frame').getBoundingClientRect();
  const block = [...document.querySelectorAll('#md-content p')].find((e) => e.textContent.includes(marker))
    .getBoundingClientRect();
  const ok = block.top - 8 <= frame.top && frame.top <= block.top
    && block.bottom <= frame.bottom && frame.bottom <= block.bottom + 8;
  return {ok, frame: [frame.top, frame.bottom], block: [block.top, block.bottom]};
}"""


def ask(page, question="איפה כתוב?"):
    page.fill("#mdSearchInput", question)
    page.click("#mdAskBtn")


def answered(page):
    return poll(page, """() => {
      const c = document.getElementById('mdSearchCount').textContent;
      const s = document.getElementById('mdAskStatus');
      return /^\\d+\\/\\d+$/.test(c) || !s.hidden;
    }""", "התשובה הוצגה")


def state(page):
    return page.evaluate(STATE_JS)


def target(page, marker, own=False):
    found = page.evaluate(TARGET_JS, [marker, own])
    assert found, marker
    return found


def encloses(frame, block, slack=8.0):
    """המסגרת סביב הבלוק — ורק סביבו: הקצוות שלה במרחק של עד ``slack`` פיקסלים מהבלוק, מבחוץ."""
    return (block["top"] - slack <= frame["top"] <= block["top"]
            and block["bottom"] <= frame["bottom"] <= block["bottom"] + slack)


# ---------------------------------------------------------------------------
# מספור מול התצוגה, והמסגרות
# ---------------------------------------------------------------------------


def test_a_range_from_the_server_lands_on_its_block(site):
    """``\\r\\n`` ושורה שכולה עוגן לפני הבלוקים, U+2028 בתוך שורה, שורה בטבלה ושורה בבלוק קוד: כל טווח שהשרת מחזיר
    נוחת על הבלוק שלו — ובבלוק הקוד, על השורה שלו בתוכו."""
    page = site.open()
    site.answer = locations("MARK-PARA", "MARK-SEP", "MARK-ROW", "MARK-CODE", "MARK-AFTER")
    ask(page)
    answered(page)

    poll(page, STABLE_JS, "הפריסה התייצבה אחרי הגלילה")
    frames = state(page)["frames"]
    assert len(frames) == 5
    for frame, (marker, tag) in zip(frames, [("MARK-PARA", "P"), ("MARK-SEP", "P"), ("MARK-ROW", "TR"),
                                             ("MARK-CODE", "PRE"), ("MARK-AFTER", "P")]):
        block = target(page, marker)
        assert block["tag"] == tag, (marker, block)
        if tag == "PRE":  # שורה אחת מתוך שתיים בבלוק — המסגרת סביבה, בתוך הבלוק
            block = page.evaluate(CODE_LINES_JS, [marker, marker])
        assert encloses(frame, block), (marker, frame, block)
    assert site.errors == []


def test_every_location_is_marked_and_the_active_one_stands_out(site):
    page = site.open()
    site.answer = locations("MARK-PARA", "MARK-AFTER", "MARK-LTR")
    ask(page)
    answered(page)

    first = state(page)
    assert first["count"] == "1/3"
    assert [f["active"] for f in first["frames"]] == [True, False, False]
    active, other = first["frames"][0], first["frames"][1]
    # אותו קו — מקווקו ובגוון של המארקר — עבה יותר ובשקיפות מלאה, והשאר דהויים.
    assert active["style"] == other["style"] == "dashed"
    assert active["color"] == other["color"] == "rgb(223, 118, 168)"
    assert active["width"] > other["width"] and active["opacity"] == 1 and other["opacity"] < 1

    page.click("#mdSearchNext")
    assert state(page)["count"] == "2/3"
    assert [f["active"] for f in state(page)["frames"]] == [False, True, False]
    page.click("#mdSearchPrev")
    page.click("#mdSearchPrev")
    assert state(page)["count"] == "3/3"


def test_a_list_item_and_a_table_row_get_the_frame_and_not_the_whole_list(site):
    """מכל לא מקבל מסגרת: פריט ברשימה — רק הטקסט שלו, בלי התת-רשימה שבתוכו; תת-פריט — רק הוא; שורה בטבלה — רק היא."""
    page = site.open()
    site.answer = locations("MARK-ITEM", "MARK-SUB", "MARK-ROW")
    ask(page)
    answered(page)

    item, sub, row = state(page)["frames"]
    assert encloses(item, target(page, "MARK-ITEM", own=True)), item
    whole_item = target(page, "MARK-SUB")
    assert item["bottom"] <= whole_item["top"] + 8, "המסגרת של הפריט נמתחה על התת-רשימה"
    assert encloses(sub, target(page, "MARK-SUB")), sub
    assert encloses(row, target(page, "MARK-ROW")), row
    table = page.evaluate("() => { const r = document.querySelector('#md-content table').getBoundingClientRect(); "
                          "return {top: r.top, bottom: r.bottom}; }")
    assert row["bottom"] - row["top"] < (table["bottom"] - table["top"]) / 2, "המסגרת של השורה נמתחה על הטבלה"


@pytest.mark.parametrize("span", ["fences", "content"])
def test_a_whole_code_block_is_framed_around_its_pre_and_not_inside_its_padding(site, span):
    """מקום שמכסה את כל הבלוק — מהגדר עד הגדר, או כל שורות התוכן — מקבל מסגרת סביב ה-``<pre>``, כמו קודם."""
    page = site.open()

    def answer(sent):
        first = numbered_line(sent, "MARK-CODE")
        start, end = (first - 1, first + 2) if span == "fences" else (first, first + 1)
        return {"found": True, "locations": [{"start": start, "end": end}]}

    site.answer = answer
    ask(page)
    answered(page)

    [frame] = state(page)["frames"]
    pre = target(page, "MARK-CODE")
    assert pre["tag"] == "PRE"
    assert frame["top"] <= pre["top"] and frame["bottom"] >= pre["bottom"], (frame, pre)


#: בלוק קוד ארוך, אחרי שורה שכולה עוגן (שהתצוגה מסירה לפני הרינדור, ולכן השורות של הבלוק מתורגמות דרך ``lineMap``),
#: עם שורה ריקה באמצע הטווח. כל סימן במילה משלו, בשורה משלו.
LONG_CODE_DOCUMENT = (
    "# בלוק קוד ארוך\n"
    "\n"
    '<a id="before-code"></a>\n'
    "פסקה לפני הבלוק\n"
    "\n"
    "```yaml\n"
    + "".join(f"line_{n}: value  # FILL{n}\n" for n in range(1, 31))
    + "start_here: yes  # MARK-FROM\n"
    "\n"
    "end_here: yes  # MARK-TO\n"
    + "".join(f"tail_{n}: value  # TAIL{n}\n" for n in range(1, 31))
    + "```\n"
    "\n"
    "פסקה אחרי הבלוק MARK-BELOW-CODE\n"
)


def test_a_location_on_some_lines_of_a_long_code_block_is_framed_around_those_lines(site):
    """מקום שמכסה רק חלק מבלוק קוד ארוך: המסגרת סביב השורות האלה בלבד — כולל שורה ריקה ביניהן — ולא סביב הבלוק כולו,
    והגלילה מביאה אותן לראש השטח הגלוי. ההחלטה של המשתמש מ-3.12.2026."""
    page = site.open(LONG_CODE_DOCUMENT)

    def answer(sent):
        return {"found": True, "locations": [{"start": numbered_line(sent, "MARK-FROM"),
                                              "end": numbered_line(sent, "MARK-TO")}]}

    site.answer = answer
    ask(page)
    answered(page)

    seen = poll(page, f"""() => {{
      const f = document.querySelector('.md-ask-frame.is-active');
      if (!f) return null;
      const r = f.getBoundingClientRect();
      const t = ({CODE_LINES_JS})(['MARK-FROM', 'MARK-TO']);
      const bar = document.getElementById('md-search').getBoundingClientRect();
      return {{ok: !f.hidden && t.top - 8 <= r.top && r.top <= t.top && t.bottom <= r.bottom && r.bottom <= t.bottom + 8
                   && r.top >= bar.bottom && r.bottom <= innerHeight,
               frame: [r.top, r.bottom], lines: [t.top, t.bottom], pre: [t.preTop, t.preBottom], bar: bar.bottom}};
    }}""", "המסגרת סביב השורות, וגלויה מתחת לסרגל")
    pre_height = seen["pre"][1] - seen["pre"][0]
    assert seen["frame"][1] - seen["frame"][0] < pre_height / 5, seen


def test_a_closed_details_block_opens_for_the_active_location(site):
    page = site.open()
    site.answer = locations("MARK-HIDDEN")
    assert page.evaluate("() => [...document.querySelectorAll('#md-content details')].every((d) => !d.open)")
    ask(page)
    answered(page)

    assert page.evaluate("() => [...document.querySelectorAll('#md-content details')].some((d) => d.open)")
    # התוכן של בלוק שנפתח נכנס באנימציה (``slideDown``) — מחכים שהמסגרת תתיישב סביב הבלוק.
    poll(page, f"""() => {{
      const f = document.querySelector('.md-ask-frame');
      const t = ({TARGET_JS})(['MARK-HIDDEN', false]);
      const r = f.getBoundingClientRect();
      return {{ok: !f.hidden && r.top <= t.top && r.top >= t.top - 8 && r.bottom >= t.bottom && r.bottom <= t.bottom + 8,
               frame: [r.top, r.bottom], target: [t.top, t.bottom]}};
    }}""", "המסגרת סביב הבלוק שנפתח")


#: המיקום שנמדד ונשמר על המסגרת הראשונה (``--md-ask-frame-top``), ביחס לעוגן שלה.
HELD_TOP_JS = "() => document.querySelector('.md-ask-frame').style.getPropertyValue('--md-ask-frame-top')"


def test_the_frame_does_not_depend_on_content_around_it_and_follows_its_own_block(site):
    """דיאגרמות ותמונות נטענות אחרי הרינדור ומשנות גבהים, אחרי שהמסגרת כבר במקומה. כאן נוסף תוכן — כמו תמונה שנטענה —
    מעל המקום, מתחתיו, ובתוך הבלוק של המקום עצמו.

    **הכלל: המיקום של מסגרת לא תלוי במה שמחוץ למקום שהיא מסמנת.** המסגרת יושבת בעוגן מיד אחרי הבלוק העליון של המקום,
    ונמדדת ביחס אליו: תוכן שנוסף מעל המקום מזיז את המקום ואת העוגן יחד, ותוכן שנוסף מתחתיו לא מזיז אף אחד מהם — ובשני
    המקרים המיקום שנשמר על המסגרת לא משתנה בכלל, והיא נשארת סביב המקום. עד דצמבר 2026 המסגרות ישבו בשכבה בסוף המסמך,
    ותוכן שנוסף מתחת למקום הזיז את השכבה ודרש מדידה מחדש — שם המיקום השמור השתנה, והבדיקה נופלת על הקוד ההוא.
    **תוכן שגדל בתוך הבלוק של המקום** כן דורש מדידה מחדש (``ResizeObserver`` על הבלוק העליון): מוטציה שמסירה אותה עוברת
    את שני המקרים הראשונים ונופלת בשלישי."""
    page = site.open()
    site.answer = locations("MARK-AFTER")
    ask(page)
    answered(page)
    poll(page, FRAME_ON_JS, "המסגרת סביב המקום", ["MARK-AFTER"])
    held = page.evaluate(HELD_TOP_JS)

    for neighbour in ("MARK-PARA", "MARK-LTR"):  # פסקה מעל המקום, והפסקה האחרונה במסמך — מתחתיו
        page.evaluate("""([marker]) => {
          const spacer = document.createElement('div');
          spacer.style.height = '240px';
          const blocks = [...document.querySelectorAll('#md-content p')].filter((e) => e.textContent.includes(marker));
          blocks[0].after(spacer);
        }""", [neighbour])
        poll(page, FRAME_ON_JS, f"המסגרת סביב המקום אחרי תוכן שנוסף אחרי {neighbour}", ["MARK-AFTER"])
        page.wait_for_timeout(200)  # זמן למדידה מחדש, אילו הייתה קורית
        assert page.evaluate(HELD_TOP_JS) == held, f"המסגרת נמדדה מחדש בגלל תוכן שנוסף אחרי {neighbour}"

    page.evaluate("""() => {
      const p = [...document.querySelectorAll('#md-content p')].find((e) => e.textContent.includes('MARK-AFTER'));
      p.appendChild(document.createElement('br'));
      p.appendChild(document.createTextNode('שורה שנוספה לפסקה של המקום'));
    }""")
    poll(page, FRAME_ON_JS, "המסגרת גדלה עם הבלוק של המקום", ["MARK-AFTER"])


#: עוצר את הרינדור של Mermaid עד ש-``window.__releaseMermaid()`` נקרא. הבאנדל חושף את הספרייה ב-``window.mermaid = ...``
#: (``webapp/static_build/md-preview-entry.js``), והמלכודת עוטפת רק את ``render``; כל השאר עובר לספרייה האמיתית.
HOLD_MERMAID_JS = """(() => {
  let gated;
  const gate = new Promise((resolve) => { window.__releaseMermaid = resolve; });
  Object.defineProperty(window, 'mermaid', {
    configurable: true,
    get() { return gated; },
    set(real) {
      gated = new Proxy(real, {
        get(target, key) {
          if (key === 'render') return async (...args) => { await gate; return target.render(...args); };
          const value = target[key];
          return typeof value === 'function' ? value.bind(target) : value;
        },
      });
    },
  });
})();"""

#: מסמך עם דיאגרמה בין שני מקומות. עד שהדיאגרמה מצוירת במקומה מכל ריק, והיא עצמה גבוהה.
MERMAID_DOCUMENT = (
    "# דיאגרמה\n"
    "\n"
    "פסקה לפני הדיאגרמה MARK-ABOVE\n"
    "\n"
    "```mermaid\n"
    "graph TD\n"
    "  A[התחלה] --> B[אמצע]\n"
    "  B --> C[סוף]\n"
    "  C --> D[עוד שלב]\n"
    "  D --> E[אחרון]\n"
    "```\n"
    "\n"
    "פסקה אחרי הדיאגרמה MARK-BELOW\n"
)


def test_the_button_appears_only_when_the_page_finished_rendering(site):
    """הכפתור מוצג רק בסוף הרינדור (``ready``, ``md:rendered``). ``MdAsk.create`` רץ באמצע הרינדור, ואחריו התצוגה עוד
    משנה את המסמך: מחליפה בלוק Mermaid במכל וממלאת אותו כשהתרשים מצויר, עוטפת בלוקי קוד, ומפצלת מסמך ארוך ("טען עוד").
    תשובה שהייתה מגיעה באמצע הייתה מסמנת אלמנטים שיוצאים מהמסמך אחר כך. כאן תרשים Mermaid אמיתי מוחזק לפני שהוא מצויר:
    הכפתור מוסתר, וכשהתרשים נכנס — הכפתור מופיע, ומקום מתחת לתרשים מסומן במקומו."""
    page = site.open(MERMAID_DOCUMENT, init_script=HOLD_MERMAID_JS, ready="""() => {
      const parts = {
        content: !!document.querySelector('#md-content [data-source-line]'),
        waiting: !document.querySelector('#md-content code.language-mermaid')
          && !document.querySelector('#md-content svg[id^="mmd_"]'),
        held: typeof window.__releaseMermaid === 'function',
        button: !!document.getElementById('mdAskBtn'),
      };
      return {ok: Object.values(parts).every(Boolean), ...parts};
    }""")
    page.wait_for_timeout(500)  # זמן לכפתור להופיע, אילו היה מופיע לפני סוף הרינדור
    held = page.evaluate("""() => ({hidden: document.getElementById('mdAskBtn').hidden,
                                    rendered: window.__mdRendered === true})""")
    assert held == {"hidden": True, "rendered": False}, held

    page.evaluate("() => window.__releaseMermaid()")
    poll(page, """() => window.__mdRendered === true && !!document.querySelector('#md-content svg[id^="mmd_"]')
      && !!document.querySelector('#mdAskBtn:not([hidden]) svg')""", "התרשים צויר והכפתור הופיע")
    site.answer = locations("MARK-BELOW")
    ask(page)
    answered(page)
    poll(page, FRAME_ON_JS, "המסגרת סביב המקום שמתחת לתרשים", ["MARK-BELOW"])
    assert site.errors == []


#: ``\r`` בודד מפריד שורות, ושורה שכולה עוגן באמצע. markdown-it מנרמל ``\r`` ל-``\n``, והשרת ממספר באותו כלל
#: (``source_lines``); חילוץ העוגנים מפצל רק לפי ``\n``. לכן התצוגה מרנדרת טקסט מנורמל (``MD_TEXT_LF``).
LONE_CR_DOCUMENT = '# כותרת\r<a id="cr-anchor"></a>\rפסקה אחרי העוגן MARK-CR\r\rפסקה שנייה MARK-CR2\n'


def test_a_document_with_lone_carriage_returns_and_an_anchor_line_lands_on_the_right_block(site):
    """במסמך שמפריד שורות ב-``\r`` בודד, עם שורה שכולה עוגן: הטווח מהשרת נוחת על הבלוק הנכון. עד שהתצוגה רינדרה טקסט
    מנורמל, חילוץ העוגנים ראה את כל המסמך כשורה אחת: העוגן לא חולץ, והמספור של הבלוקים לא התאים למפה של השורות."""
    page = site.open(LONE_CR_DOCUMENT)
    site.answer = locations("MARK-CR2", "MARK-CR")
    ask(page)
    answered(page)

    now = state(page)
    assert now["count"] == "1/2", now
    assert encloses(now["frames"][0], target(page, "MARK-CR2")), now
    assert page.evaluate("() => !!document.getElementById('cr-anchor')"), "העוגן לא חולץ"


def test_a_location_on_an_empty_line_is_dropped_and_alone_it_is_not_found(site):
    page = site.open()
    blank = DOCUMENT.replace("\r\n", "\n").split("\n").index("") + 1
    site.answer = lambda sent: {"found": True, "locations": [{"start": blank, "end": blank}]}
    ask(page)
    answered(page)

    now = state(page)
    assert now["frames"] == [] and now["count"] == "לא נמצא" and now["status"], now

    site.answer = lambda sent: {"found": True, "locations": [
        {"start": blank, "end": blank}, {"start": numbered_line(sent, "MARK-PARA"), "end": numbered_line(sent, "MARK-PARA")}]}
    ask(page, "שאלה אחרת")
    answered(page)
    assert state(page)["count"] == "1/1"


def test_the_text_does_not_move_when_the_frames_appear(site):
    """העוגנים של המסגרות נכנסים בין הבלוקים של המסמך, והטקסט לא זז — לא לרוחב, לא בגובה, וגם לא למטה: בגובה אפס, בלי
    ריפוד ומרווח, המרווחים של הבלוקים מתמזגים דרכם. כולל מקום על הכותרת הראשונה במסמך — עוגן לפניה היה מחזיר לה את
    המרווח העליון ש-``#md-content > :first-child`` מבטל — ושני מקומות באותו בלוק עליון (פריט ותת-פריט ברשימה אחת).

    רק בלוקים מצוירים (``checkVisibility``): המיקום של תוכן בבלוק מתקפל סגור אינו מתאר שום דבר על המסך, והאנימציה של
    התוכן שלו (``slideDown`` על ``.details-content``) יכולה עוד לחול עליו כשנלקחת התמונה הראשונה — בהרצה תחת עומס
    הפסקה שבתוכו נמדדה 10 פיקסלים גבוה יותר לפני השאלה מאשר אחריה, בלי קשר למסגרות."""
    page = site.open()
    blocks_js = ("() => { const top = document.getElementById('md-content').getBoundingClientRect().top; "
                 "return [...document.querySelectorAll('#md-content [data-source-line]')].filter((e) => e.checkVisibility())"
                 ".map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.width, r.height, r.top - top]; }); }")
    before = page.evaluate(blocks_js)

    def answer(sent):
        spots = [{"start": 1, "end": 1}]  # "# מסמך בדיקה" — הבלוק הראשון במסמך
        for marker in ("MARK-PARA", "MARK-ITEM", "MARK-SUB", "MARK-ROW"):
            line = numbered_line(sent, marker)
            spots.append({"start": line, "end": line})
        return {"found": True, "locations": spots}

    site.answer = answer
    ask(page)
    answered(page)

    assert len(state(page)["frames"]) == 5
    assert page.evaluate(blocks_js) == before


def test_the_frame_spans_the_width_of_the_text_in_rtl_and_ltr_paragraphs(site):
    """הרוחב מה-CSS, בתכונות לוגיות — לא מהמדידה: אותו רוחב לפסקה בעברית ולפסקה באנגלית, מעט מעבר לרוחב הטקסט."""
    page = site.open()
    site.answer = locations("MARK-PARA", "MARK-LTR")
    ask(page)
    answered(page)

    rtl, ltr = state(page)["frames"]
    box = page.evaluate("""() => { const c = document.getElementById('md-content');
      const r = c.getBoundingClientRect(), cs = getComputedStyle(c);
      return {left: r.left + parseFloat(cs.paddingLeft), right: r.right - parseFloat(cs.paddingRight),
              paperLeft: r.left, paperRight: r.right}; }""")
    for frame in (rtl, ltr):
        assert box["paperLeft"] <= frame["left"] < box["left"], (frame, box)
        assert box["right"] < frame["right"] <= box["paperRight"], (frame, box)
    assert (rtl["left"], rtl["right"]) == (ltr["left"], ltr["right"])


# ---------------------------------------------------------------------------
# הציטוט
# ---------------------------------------------------------------------------


def test_a_quote_across_code_and_strong_is_highlighted_and_keeps_their_style(site):
    page = site.open()
    style_js = """() => { const s = [...document.querySelectorAll('#md-content strong')].find((e) => e.textContent === 'הדגשה');
      const c = [...document.querySelectorAll('#md-content code')].find((e) => e.textContent.includes('קוד_עם_קו'));
      const cs = getComputedStyle(s), cc = getComputedStyle(c);
      return {weight: cs.fontWeight, codeFont: cc.fontFamily, codePad: cc.paddingInlineStart,
              fill: getComputedStyle(s, '::highlight(md-ask-quote-active)').backgroundColor}; }"""
    before = page.evaluate(style_js)
    site.answer = locations(("MARK-INLINE", INLINE_QUOTE), "MARK-PARA")
    ask(page)
    answered(page)

    now = state(page)
    assert now["active"] == [INLINE_SHOWN], now
    # ציטוט שנמצא הוא הסימון של המקום — בלי מסגרת. המקום השני (בלי ציטוט) — במסגרת.
    assert len(now["frames"]) == 1 and encloses(now["frames"][0], target(page, "MARK-PARA"))
    after = page.evaluate(style_js)
    assert (after["weight"], after["codeFont"], after["codePad"]) == (
        before["weight"], before["codeFont"], before["codePad"])
    assert after["fill"] == "rgb(255, 154, 201)", after  # ``--sticky-mark-bg``

    page.click("#mdSearchNext")
    now = state(page)
    assert now["active"] == [] and now["others"] == [INLINE_SHOWN], now


def test_a_quote_with_a_different_character_falls_back_to_the_frame(site):
    """המודל שינה תו אחד בציטוט. המקום לא נפסל — הטווח נכון — והוא מסומן במסגרת, בלי הודעה."""
    page = site.open()
    site.answer = locations(("MARK-INLINE", INLINE_QUOTE.replace("שחוצה", "שחוצה!")))
    ask(page)
    answered(page)

    now = state(page)
    assert now["active"] == [] and now["status"] == ""
    assert len(now["frames"]) == 1 and encloses(now["frames"][0], target(page, "MARK-INLINE"))


#: אותה מחרוזת בכמה שורות של בלוק אחד: בלוק קוד (כמו ``npm ci`` בהערה ובפקודה של ``render.yaml``) — הבלוק כולו הוא
#: ``<code>`` אחד — ופסקה של שתי שורות. ושורת טבלה שהציטוט בתא השני שלה: markdown-it כותב ``\n`` בין התאים.
#: ובלוק קוד מוזח (ארבעה רווחים): הסימון שלו על ה-``<pre>`` ולא על ה-``<code>``, ואין לו שורת גדר.
REPEATED_IN_BLOCKS_DOCUMENT = (
    "# אותה מחרוזת בכמה שורות\n"
    "\n"
    "```yaml\n"
    "# npm ci installs from the lockfile MARK-COMMENT\n"
    "buildCommand: npm ci  # MARK-COMMAND\n"
    "startCommand: npm start\n"
    "```\n"
    "\n"
    "שורה ראשונה עם npm ci\n"
    "שורה שנייה עם npm ci MARK-SOFT\n"
    "\n"
    "| שלב | פקודה |\n"
    "|---|---|\n"
    "| בנייה | npm ci MARK-CELL |\n"
    "\n"
    "    # npm ci in an indented block\n"
    "    npm ci  # MARK-INDENTED\n"
)

#: איפה מתחילה ההדגשה הפעילה: הטקסט של הצומת שבו היא מתחילה, השורה בתוך ה-``<code>`` (מספר ה-``\n`` לפניה) כשהיא
#: בבלוק קוד, והטקסט של שורת הטבלה כשהיא בטבלה.
ACTIVE_QUOTE_JS = """() => {
  const ranges = CSS.highlights.get('md-ask-quote-active');
  if (!ranges) return null;
  const [range] = [...ranges];
  const parent = range.startContainer.parentElement;
  const code = parent.closest('code');
  let codeLine = null;
  if (code) {
    const before = document.createRange();
    before.setStart(code, 0);
    before.setEnd(range.startContainer, range.startOffset);
    codeLine = (before.toString().match(/\\n/g) || []).length;
  }
  const row = parent.closest('tr');
  return {text: range.toString(), node: range.startContainer.textContent, codeLine,
          row: row ? row.textContent : null};
}"""


@pytest.mark.parametrize("marker, check", [
    ("MARK-COMMAND", lambda found: found["codeLine"] == 1),
    ("MARK-SOFT", lambda found: "MARK-SOFT" in found["node"]),
    ("MARK-CELL", lambda found: found["row"] is not None and "MARK-CELL" in found["row"]),
    ("MARK-INDENTED", lambda found: found["codeLine"] == 1),
], ids=["code-block", "second-line-of-paragraph", "second-table-cell", "indented-code-block"])
def test_a_quote_is_highlighted_only_on_the_lines_of_its_location(site, marker, check):
    """הציטוט מחופש בבלוק שלם, אבל מקום הוא טווח שורות. ``npm ci`` מופיע במסמך בכמה שורות של אותו בלוק, והמקום הוא
    שורה אחת: ההדגשה עליה, ולא על ההופעה הראשונה בבלוק. בשורת טבלה — גם כשהציטוט בתא השני, אחרי ``\n`` שאינו מעבר
    שורה במקור."""
    page = site.open(REPEATED_IN_BLOCKS_DOCUMENT)
    site.answer = locations((marker, "npm ci"))
    ask(page)
    answered(page)

    found = page.evaluate(ACTIVE_QUOTE_JS)
    assert found and found["text"] == "npm ci" and check(found), found
    assert state(page)["frames"] == []


def test_a_quote_that_appears_only_outside_the_lines_of_its_location_falls_back_to_the_frame(site):
    """הציטוט מופיע בבלוק הקוד, אבל רק בשורה אחרת משורת המקום: זה לא הציטוט, והמקום מסומן במסגרת."""
    page = site.open(REPEATED_IN_BLOCKS_DOCUMENT)
    site.answer = locations(("MARK-COMMAND", "installs from the lockfile"))
    ask(page)
    answered(page)

    now = state(page)
    assert now["active"] == [] and len(now["frames"]) == 1, now


def test_a_browser_without_css_highlights_gets_the_frame_without_an_error(site):
    page = site.open(init_script="delete window.Highlight; if (window.CSS) { try { delete CSS.highlights; } catch (e) {} "
                                 "Object.defineProperty(CSS, 'highlights', {value: undefined}); }")
    assert page.evaluate("() => !(window.CSS && CSS.highlights)")
    site.answer = locations(("MARK-INLINE", INLINE_QUOTE))
    ask(page)
    answered(page)

    now = state(page)
    assert now["count"] == "1/1" and len(now["frames"]) == 1
    assert encloses(now["frames"][0], target(page, "MARK-INLINE"))
    assert site.errors == []


# ---------------------------------------------------------------------------
# הממשק
# ---------------------------------------------------------------------------


def test_enter_stays_a_literal_search_and_sends_nothing_to_the_model(site):
    page = site.open()
    page.fill("#mdSearchInput", "MARK-PARA")
    page.press("#mdSearchInput", "Enter")

    now = state(page)
    assert now["literal"] == 1 and now["count"] == "1/1"
    assert site.asks == []


def test_a_new_question_clears_the_literal_search_and_a_new_search_clears_the_answer(site):
    page = site.open()
    page.fill("#mdSearchInput", "MARK")
    page.press("#mdSearchInput", "Enter")
    assert state(page)["literal"] > 1

    site.answer = locations("MARK-PARA", "MARK-ROW")
    page.click("#mdAskBtn")
    answered(page)
    now = state(page)
    assert now["literal"] == 0 and len(now["frames"]) == 2 and now["count"] == "1/2"

    page.press("#mdSearchInput", "Enter")
    now = state(page)
    assert now["frames"] == [] and now["literal"] > 1


def test_the_clear_button_removes_the_answer(site):
    page = site.open()
    site.answer = locations(("MARK-INLINE", INLINE_QUOTE), "MARK-PARA")
    ask(page)
    answered(page)

    page.click("#mdSearchClear")

    now = state(page)
    assert now["frames"] == [] and now["active"] == [] and now["others"] == [] and now["count"] == ""
    assert page.evaluate("() => document.querySelectorAll('.md-ask-anchor').length") == 0


def test_while_asking_the_counter_says_searching_and_the_button_waits(site):
    page = site.open()
    site.hold = True
    ask(page)
    poll(page, "() => document.getElementById('mdSearchCount').classList.contains('is-thinking')", "מחפש")

    now = state(page)
    assert now["thinking"] and now["running"] and now["count"] == "מחפש"
    assert page.evaluate("() => !!document.querySelector('#mdSearchCount .agent-thinking-dots')")
    # כפתור ``aria-disabled`` ולא ``disabled``: לחיצה נוספת לא שולחת בקשה שנייה.
    assert page.evaluate("() => document.getElementById('mdAskBtn').disabled") is False
    page.evaluate("() => document.getElementById('mdAskBtn').click()")
    page.wait_for_timeout(200)
    assert len(site.asks) == 1

    site.hold = False
    route = site.held.pop()
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps({"ok": True, "found": True, "locations": [{"start": 6, "end": 6}]}))
    answered(page)
    now = state(page)
    assert not now["running"] and not now["thinking"] and now["count"] == "1/1"


def test_an_answer_that_arrives_after_a_new_search_is_not_shown(site):
    """האחרונה שהתחילה היא שמוצגת: תשובה של שאלה שמגיעה אחרי חיפוש מילולי חדש — לא מסמנת, לא גוללת, ולא משנה את מצב
    הכפתור."""
    page = site.open()
    site.hold = True
    ask(page, "MARK-PARA")
    poll(page, "() => document.getElementById('mdAskBtn').getAttribute('aria-disabled') === 'true'", "השאלה רצה")

    page.press("#mdSearchInput", "Enter")
    page.wait_for_timeout(200)  # הביטול של השאלה (``abort``) נדחה ברגע הבא — שלא ישאיר אחריו הודעה
    after_search = state(page)
    assert (after_search["literal"], after_search["count"], after_search["status"]) == (1, "1/1", "")
    assert not after_search["running"]
    scrolled = poll(page, """async () => {
      const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
      const a = document.body.scrollTop; for (let i = 0; i < 5; i += 1) await frame();
      return {ok: document.body.scrollTop === a, top: a};
    }""", "הגלילה של החיפוש המילולי נגמרה")["top"]

    route = site.held.pop()
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps({"ok": True, "found": True, "locations": [{"start": 30, "end": 30}]}))
    page.wait_for_timeout(500)
    now = state(page)
    assert (now["frames"], now["count"], now["status"], now["running"]) == ([], "1/1", "", False)
    assert page.evaluate("() => document.body.scrollTop") == scrolled


def test_a_failure_says_its_reason(site, monkeypatch):
    monkeypatch.setattr(site.svc, "MAX_FILE_BYTES", 10)
    page = site.open()
    ask(page)
    answered(page)

    now = state(page)
    assert now["count"] == "שגיאה" and "גדול מדי" in now["status"] and "10" in now["status"], now
    assert now["frames"] == []


def test_not_found_says_so_and_not_as_no_results(site):
    page = site.open()
    site.answer = lambda sent: {"found": False}
    ask(page)
    answered(page)

    now = state(page)
    assert now["count"] == "לא נמצא" and now["status"] and "אין תוצאות" not in now["count"]


def test_a_location_in_the_part_of_a_long_document_that_is_not_loaded_yet_loads_it(site):
    """מסמך ארוך נטען בחלקים ("טען עוד"). מקום בחלק שעוד לא בעמוד — החלק נטען, והמקום מסומן."""
    text = "\n\n".join(f"פסקה מספר {n}" for n in range(1, 1200)) + "\n\nהפסקה האחרונה MARK-END\n"
    page = site.open(text)
    # בתוך המסמך המרונדר — הטקסט הגולמי מוטמע בעמוד כ-JSON (``#mdText``), ושם הוא תמיד.
    assert page.evaluate("() => !document.getElementById('md-content').textContent.includes('MARK-END')")
    site.answer = locations("MARK-END")
    ask(page)
    answered(page)

    now = state(page)
    assert now["count"] == "1/1" and len(now["frames"]) == 1
    # הבלוקים שנטענו נכנסים באנימציה (``#md-content > *``) — מחכים שהמסגרת תתיישב סביב הבלוק.
    poll(page, f"""() => {{
      const f = document.querySelector('.md-ask-frame').getBoundingClientRect();
      const t = ({TARGET_JS})(['MARK-END', false]);
      return {{ok: f.top <= t.top && f.top >= t.top - 8 && f.bottom >= t.bottom && f.bottom <= t.bottom + 8,
               frame: [f.top, f.bottom], target: [t.top, t.bottom]}};
    }}""", "המסגרת סביב הבלוק שנטען")


#: אף אנימציה לא רצה בתוך המסמך — כמו ``STABLE_JS``, בלי לדרוש שהבלוקים לא זזו (הגלילה של התשובה מזיזה אותם).
STILL_JS = """() => !document.getAnimations().some((a) => a.playState === 'running' && a.effect && a.effect.target
  && document.getElementById('md-content').contains(a.effect.target))"""


def test_a_code_block_in_the_loaded_part_is_framed_whole_without_navigating(site):
    """**מסגרת שתפסה רק את רוב הבלוק, עד שעברו למקום אחר וחזרו.** הבלוקים של החלק שנטען ("טען עוד") נכנסים לעמוד
    באנימציה (``fadeIn`` של ``#md-content > *`` ושל ``#md-content pre``) שמקטינה אותם בהתחלה, ו-``getBoundingClientRect``
    מחזיר את המלבן המוקטן. עד דצמבר 2026 המסגרת נמדדה באמצע האנימציה, ומאחר ש-``transform`` אינו משנה גודל, שום
    ``ResizeObserver`` לא מדד אותה שוב כשהאנימציה נגמרה: נמדד על בלוק קוד כזה — מסגרת נמוכה ב-11.5 פיקסלים וקצרה ב-33,
    לתמיד. כאן מחכים רק שהאנימציות ייגמרו, בלי ▲▼, והמסגרת צריכה להיות סביב הבלוק כולו."""
    text = ("\n\n".join(f"פסקה מספר {n}" for n in range(1, 1200))
            + "\n\n```python\nfirst = 1  # MARK-LOADED\nsecond = 2\nthird = 3\nfourth = 4\n```\n")
    page = site.open(text)
    assert page.evaluate("() => !document.getElementById('md-content').textContent.includes('MARK-LOADED')")

    def answer(sent):
        first = numbered_line(sent, "MARK-LOADED")
        return {"found": True, "locations": [{"start": first - 1, "end": first + 4}]}  # מהגדר עד הגדר

    site.answer = answer
    ask(page)
    answered(page)
    poll(page, STILL_JS, "האנימציות של החלק שנטען נגמרו")

    [frame] = state(page)["frames"]
    pre = target(page, "MARK-LOADED")
    assert pre["tag"] == "PRE"
    assert encloses(frame, pre), (frame, pre)


def test_the_frame_waits_for_an_animation_on_a_block_inside_the_top_level_block(site):
    """מה שנמדד הוא לרוב צאצא של הבלוק העליון — פריט בתוך רשימה, שורה בתוך טבלה, ``<pre>`` בתוך העטיפה של בלוק קוד —
    ולכן ההמתנה כוללת אנימציות על כל מה שבתוך הבלוקים העליונים (``getAnimations({subtree: true})`` של ``Element``).
    כאן רק תת-הפריט ברשימה זז (``scale``), ולא הרשימה: בלי ``subtree`` המסגרת נמדדת מיד, על המלבן המוקטן, ונשארת
    כזו — ``transform`` אינו שינוי גודל שמודד שוב."""
    page = site.open()
    site.hold = True
    ask(page)
    poll(page, "() => document.getElementById('mdAskBtn').getAttribute('aria-disabled') === 'true'", "השאלה רצה")
    page.evaluate("""() => {
      const li = [...document.querySelectorAll('#md-content li')].find((e) => e.textContent.includes('MARK-SUB'));
      li.animate([{transform: 'scale(0.5)'}, {transform: 'none'}], {duration: 1200});
    }""")
    line = site.svc.source_lines(DOCUMENT).index(next(
        text for text in site.svc.source_lines(DOCUMENT) if "MARK-SUB" in text)) + 1
    site.hold = False
    site.held.pop().fulfill(status=200, content_type="application/json",
                            body=json.dumps({"ok": True, "found": True, "locations": [{"start": line, "end": line}]}))
    answered(page)
    poll(page, STILL_JS, "האנימציה של תת-הפריט נגמרה")

    [frame] = state(page)["frames"]
    assert encloses(frame, target(page, "MARK-SUB")), (frame, target(page, "MARK-SUB"))


def test_an_animation_paused_while_the_frame_waits_for_it_does_not_hold_the_frame_forever(site):
    """המדידה מחכה ל-``finished`` של אנימציה שמזיזה את הבלוק — אבל אנימציה שנעצרה באמצע (``pause()``, או
    ``animation-play-state: paused``) לא מקיימת את ``finished`` לעולם. בלי דדליין על ההמתנה כולה, המסגרת נשארה מוסתרת
    והמקום לא נגלל, לתמיד. כאן האנימציה רצה כשהתשובה מוצגת, ונעצרת אחרי שההמתנה כבר התחילה (המונה כבר אומר "1/1")."""
    page = site.open()
    site.hold = True
    ask(page)
    poll(page, "() => document.getElementById('mdAskBtn').getAttribute('aria-disabled') === 'true'", "השאלה רצה")
    page.evaluate("""() => {
      const p = [...document.querySelectorAll('#md-content p')].find((e) => e.textContent.includes('MARK-AFTER'));
      window.__moving = p.animate([{transform: 'translateY(30px)'}, {transform: 'none'}], {duration: 1500});
    }""")
    line = site.svc.source_lines(DOCUMENT).index(next(
        text for text in site.svc.source_lines(DOCUMENT) if "MARK-AFTER" in text)) + 1
    site.hold = False
    site.held.pop().fulfill(status=200, content_type="application/json",
                            body=json.dumps({"ok": True, "found": True, "locations": [{"start": line, "end": line}]}))
    poll(page, "() => document.getElementById('mdSearchCount').textContent === '1/1'", "התשובה הוצגה")
    page.evaluate("() => window.__moving.pause()")

    poll(page, "() => { const f = document.querySelector('.md-ask-frame'); return !!f && !f.hidden; }",
         "המסגרת הוצגה למרות האנימציה שנעצרה")


def test_the_active_location_is_brought_into_view_below_the_sticky_toolbar(site):
    """ראש המקום הפעיל עולה לראש השטח הגלוי, מתחת לסרגל החיפוש שנצמד בזמן חיפוש. בוובאפ ``body`` הוא שנגלל ולא החלון
    (``scrollerOf`` ב-``utils/mark-frame.js``) — גלילה של החלון לא הייתה מזיזה כלום."""
    page = site.open()
    site.answer = locations("MARK-LTR")
    assert page.evaluate("() => document.body.scrollTop") == 0
    ask(page)
    answered(page)

    seen = poll(page, """() => {
      const f = document.querySelector('.md-ask-frame.is-active').getBoundingClientRect();
      const bar = document.getElementById('md-search').getBoundingClientRect();
      return {ok: f.top >= bar.bottom && f.bottom <= innerHeight, frame: [f.top, f.bottom], bar: bar.bottom,
              scrolled: document.body.scrollTop};
    }""", "המקום הפעיל גלוי מתחת לסרגל")
    assert seen["scrolled"] > 0, seen


def test_editing_the_text_keeps_the_answer_and_a_running_question(site):
    """שינוי של הטקסט בתיבה אינו נוגע בשאלה (החלטת המשתמש מ-3.12.2026): התשובה שמוצגת נשארת, עם הניווט שלה, ושאלה שעוד
    רצה ממשיכה ומוצגת כשהיא מגיעה — היא כבר שולמה. מבטלים רק Enter, ✕ ושאלה חדשה (הטסטים שלהם למעלה)."""
    page = site.open()
    site.answer = locations("MARK-PARA", "MARK-ROW")
    ask(page, "שאלה")
    answered(page)

    page.type("#mdSearchInput", " נוספת")
    kept = state(page)
    assert (len(kept["frames"]), kept["count"], kept["status"]) == (2, "1/2", ""), kept
    page.click("#mdSearchNext")
    assert state(page)["count"] == "2/2"

    site.hold = True
    ask(page, "שאלה שנייה")
    poll(page, "() => document.getElementById('mdAskBtn').getAttribute('aria-disabled') === 'true'", "השאלה רצה")
    page.type("#mdSearchInput", "!")
    line = site.svc.source_lines(DOCUMENT).index(next(
        text for text in site.svc.source_lines(DOCUMENT) if "MARK-ROW" in text)) + 1
    site.held.pop().fulfill(status=200, content_type="application/json",
                            body=json.dumps({"ok": True, "found": True, "locations": [{"start": line, "end": line}]}))
    answered(page)
    now = state(page)
    assert (now["count"], now["running"]) == ("1/1", False), now
    assert encloses(now["frames"][0], target(page, "MARK-ROW")), now


def test_the_thinking_motion_is_shared_with_the_extract_button(site):
    """"מחפש" במקום המונה ו"מחלץ" על הכפתור של "חלץ" — אותו תוכן (``AgentUi.thinkingHtml``) ואותה תנועה
    (``agent-thinking-*`` ב-``global_search.css``, שנטען בכל עמוד). הכפתור של "חלץ" נבנה כאן בצורה ש-
    ``setDocsExtractRunning`` בונה אותו, כי הבדיקות של עמוד הקבצים דורשות מונגו אמיתי."""
    page = site.open()
    site.hold = True
    ask(page)
    poll(page, "() => document.getElementById('mdSearchCount').classList.contains('is-thinking')", "מחפש")

    motion = page.evaluate("""() => {
      const button = document.createElement('button');
      button.className = 'btn btn-secondary btn-icon docs-extract-btn is-running is-thinking';
      button.innerHTML = window.AgentUi.thinkingHtml('מחלץ');
      document.body.appendChild(button);
      const read = (root) => ({
        label: getComputedStyle(root.querySelector('.agent-thinking-label')).animationName,
        color: getComputedStyle(root.querySelector('.agent-thinking-label')).color,
        dot: getComputedStyle(root.querySelector('.agent-thinking-dots span')).animationName,
      });
      return {extract: read(button), ask: read(document.getElementById('mdSearchCount'))};
    }""")

    expected = {"label": "docsExtractShine", "color": "rgba(0, 0, 0, 0)", "dot": "docsExtractDot"}
    assert motion == {"extract": expected, "ask": expected}, motion
    site.hold = False
    site.held.pop().fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "found": False}))
