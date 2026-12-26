""""סכם את המסמך" בכרומיום אמיתי — העמוד האמיתי של ``/md/<id>``, הנתיבים האמיתיים, ומודל מדומה.

**איך העמוד מוגש.** הוובאפ האמיתי מול מסד מדומה (``tests/_fake_mongo.py``), עם משתמש פרימיום מחובר ב-``test_client``:
כל בקשה של הדפדפן לאתר הבדיקה עוברת ל-``test_client`` — העמוד, הסטטיקה, הסיכום (``api_file_summary``), והפתקים של
הקובץ (``/api/sticky-notes/<file_id>``: הטעינה של מנהל הפתקים, והיצירה). בקשה לאתר אחר נחסמת. **המודל מדומה:** הוא
מחזיר את הסיכום שהבדיקה קבעה, ומקליט את ההודעה שהשרת שלח אליו.

**מה נבדק:** הכפתור שמחכה לסוף הרינדור, החלון (``<dialog>`` בשכבה העליונה, גם במסך מלא), הדוגמאות שמוסיפות לשדה,
הרמה שחובה ושמוכנסת ומוחלפת בשדה, "מסכם", הסיכום כ-Markdown ובלי HTML של המודל ובלי מזהים, ההעתקה, השמירה כפתק על
המסמך — השם "סיכום" והגוף, הפתק שמופיע בעמוד מיד ובאותו מקום ובאותו גודל כמו פתק מ-➕, הפתק שגלוי כשסוגרים את החלון,
"נשמר ✓", סיכום שני באותו שם, שמירה שהתשובה שלה אבדה ונשמרת שוב, וקובץ גדול — "ארוך יותר / קצר יותר", סגירה באמצע
ריצה שמבטלת וסגירה אחרי סיכום ששומרת, Escape, הודעת שגיאה, החלון בתוך המסך בטלפון, והניגודיות של הטקסט על הנייר.
השרת לבד — ``tests/test_file_summary_service.py``; השדה והשמירה דרך הבקר ב-node — ``tests/md-summary.test.js``.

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
from services.shared_theme_service import BUILTIN_THEMES  # noqa: E402

HOST = "ck.test"
ORIGIN = f"https://{HOST}"
PREMIUM = 2

DOCUMENT = "# מסמך בדיקה\n\nפסקה ראשונה של המסמך.\n\n## סעיף\n\n- פריט א\n- פריט ב\n"
SUMMARY = "## עיקרי המסמך\n\n- נקודה **ראשונה**\n- נקודה שנייה עם `קוד`\n\nפסקה אחרונה."

BALANCED = "כלול את כל הרעיונות והפרטים המהותיים, באורך המינימלי הנדרש להבנתם."
DETAILED = "כלול את כל הרעיונות והפרטים המהותיים, וגם רעיונות משניים, הסברים, הקשרים ופרטים בעלי ערך."
CONCISE = "כלול רק את המידע ההכרחי להבנת עיקרי המסמך."


def _completion(content: str, finish_reason: str) -> ChatCompletion:
    return ChatCompletion.model_validate({
        "id": "c1", "object": "chat.completion", "created": 0, "model": "summary-model",
        "choices": [{"index": 0, "finish_reason": finish_reason, "message": {"role": "assistant", "content": content}}],
    })


class _Model:
    """``client_factory`` של השירות: מחזיר את ``world.summary`` עם ``world.finish``, ומקליט את מה שנשלח."""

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
        self.world.sent.append(kwargs["messages"][1]["content"])
        return _completion(self.world.summary, self.world.finish)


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
    from services import file_summary_service as svc

    db = FakeDB()
    world = SimpleNamespace(summary=SUMMARY, finish="stop", sent=[], requests=[], hold=False, held=[], errors=[],
                            db=db, limited={}, urls=[], lose_note_answer=False)
    for name, value in {"FILE_SUMMARY_API_KEY": "summary-key", "FILE_SUMMARY_BASE_URL": "https://llm.example.test/v1/",
                        "FILE_SUMMARY_MODEL": "summary-model"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PREMIUM_USER_IDS", str(PREMIUM))
    monkeypatch.setenv("ADMIN_USER_IDS", "1")
    monkeypatch.setattr(wa, "get_db", lambda: db)
    monkeypatch.setattr(svc, "_openai_client", _Model(world))
    monkeypatch.setattr(svc, "deadline_enforceable", lambda: True)
    monkeypatch.setattr(svc, "emit_event", lambda *args, **kwargs: None)
    monkeypatch.setitem(wa.app.config, "SECRET_KEY", "md-summary-browser")
    client = wa.app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = PREMIUM
        sess["user_data"] = {"id": PREMIUM}

    def serve(request):
        url = urlsplit(request.url)
        return client.open(url.path + (f"?{url.query}" if url.query else ""), method=request.method,
                           data=request.post_data_buffer,
                           headers={"Content-Type": request.headers.get("content-type", ""),
                                    "Accept": request.headers.get("accept", "")})

    def forward(route):
        response = serve(route.request)
        headers = {k: v for k, v in response.headers.items()
                   if k.lower() in ("content-type", "content-security-policy", "location")}
        return route.fulfill(status=response.status_code, body=response.data, headers=headers)

    def handle(route):
        request = route.request
        url = urlsplit(request.url)
        world.urls.append(request.url)
        if url.hostname != HOST:
            return route.abort()
        if world.lose_note_answer and request.method == "POST" and url.path.startswith("/api/sticky-notes/"):
            # הפתק נשמר בשרת, והתשובה אבדה בדרך — כמו רשת שנפלה אחרי שהבקשה הגיעה.
            world.lose_note_answer = False
            serve(request)
            return route.abort("connectionreset")
        if request.method == "POST" and url.path.endswith("/summary"):
            world.requests.append(json.loads(request.post_data or "{}"))
            if world.hold:
                world.held.append(route)
                return None
        # ``/api/<קבוצה>/...`` — ``file`` לסיכום, ``sticky-notes`` לפתקים של הקובץ.
        group = url.path.split("/")[2] if url.path.startswith("/api/") else None
        limited = world.limited.get(group)
        if limited is not None:
            # התשובה של מגבלת הקצב כמו שהשרת שולח אותה: ``errorhandler(429)`` ב-``webapp/app.py`` לנתיב הסיכום, ו-
            # ``notes_rate_limit`` ב-``webapp/sticky_notes_api.py`` לנתיבי הפתקים.
            return route.fulfill(status=429, body=json.dumps(limited), headers={"content-type": "application/json"})
        return forward(route)

    def release():
        while world.held:
            forward(world.held.pop(0))

    context = browser.new_context(viewport={"width": 1000, "height": 800}, device_scale_factor=1,
                                  permissions=["clipboard-read", "clipboard-write"])
    context.route("**/*", handle)
    pages = []

    def add_file(text=DOCUMENT, name="doc.md", large=False, version=1):
        file_id = ObjectId()
        if large:
            db.large_files.insert_one({"_id": file_id, "user_id": PREMIUM, "file_name": name, "content": text,
                                       "programming_language": "markdown", "is_active": True})
        else:
            db.code_snippets.insert_one({"_id": file_id, "user_id": PREMIUM, "file_name": name, "code": text,
                                         "programming_language": "markdown", "version": version, "is_active": True})
        return file_id

    def open_page(file_id=None, *, viewport=None):
        file_id = file_id or add_file()
        page = context.new_page()
        if viewport:
            page.set_viewport_size(viewport)
        pages.append(page)
        page.on("pageerror", lambda exc: world.errors.append(str(exc)))
        page.add_init_script(RENDERED_FLAG_JS)
        page.goto(f"{ORIGIN}/md/{file_id}")
        poll(page, READY_JS, "העמוד רונדר והכפתור מוכן")
        return page

    world.open = open_page
    world.add_file = add_file
    world.release = release
    world.client = client
    try:
        yield world
    finally:
        for page in pages:
            page.close()
        context.close()


RENDERED_FLAG_JS = "document.addEventListener('md:rendered', () => { window.__mdRendered = true; });"

READY_JS = """() => window.__mdRendered === true
  && !!document.querySelector('#mdSummaryBtn:not([hidden]) svg')
  && document.fonts.status === 'loaded'"""

#: המצב של החלון: פתוח בשכבה העליונה, השדה, הרמה, ההודעות, הסיכום והכפתורים שלו.
STATE_JS = """() => {
  const d = document.getElementById('mdSummaryDialog');
  const q = (s) => d.querySelector(s);
  const checked = d.querySelector('.md-summary-level-input:checked');
  const result = q('.md-summary-result');
  const status = q('.md-summary-status');
  const action = (name) => { const b = q(`[data-summary-action="${name}"]`);
    return {hidden: b.hidden, text: b.textContent, disabled: b.getAttribute('aria-disabled') === 'true'}; };
  return {
    open: d.open, modal: d.matches(':modal'),
    instructions: q('.md-summary-instructions').value,
    level: checked ? checked.value : null,
    status: status.hidden ? '' : status.textContent,
    thinking: status.classList.contains('is-thinking'),
    running: q('.md-summary-run').getAttribute('aria-disabled') === 'true',
    resultShown: !result.hidden,
    output: q('.md-summary-output').innerHTML,
    resultStatus: q('.md-summary-result-status').hidden ? '' : q('.md-summary-result-status').textContent,
    copy: action('copy'), save: action('save'), shorter: action('shorter'), longer: action('longer'),
  };
}"""


def state(page):
    return page.evaluate(STATE_JS)


def open_dialog(page):
    page.click("#mdSummaryBtn")
    poll(page, "() => document.getElementById('mdSummaryDialog').open", "החלון נפתח")


def choose(page, key):
    page.click(f".md-summary-level:has(input[value='{key}'])")


def run(page):
    page.click(".md-summary-run")


def summarized(page):
    return poll(page, """() => {
      const d = document.getElementById('mdSummaryDialog');
      return !d.querySelector('.md-summary-result').hidden || !d.querySelector('.md-summary-status').hidden
        && !d.querySelector('.md-summary-status').classList.contains('is-thinking');
    }""", "הסיכום הגיע או שהוצגה הודעה")


def notes(world):
    return [doc for doc in world.db.sticky_notes.docs]


def note_body(doc):
    return doc["content"]


# ---------------------------------------------------------------------------
# הכפתור והחלון
# ---------------------------------------------------------------------------


def test_the_button_waits_for_the_render_and_opens_a_modal_dialog_with_the_form(site):
    page = site.open()

    assert page.evaluate("() => document.getElementById('mdSummaryDialog').open") is False
    open_dialog(page)

    s = state(page)
    assert s["modal"] is True and s["instructions"] == "" and s["level"] is None and not s["resultShown"]
    assert page.evaluate("() => document.activeElement.id") == "mdSummaryInstructions"
    examples = page.eval_on_selector_all(".md-summary-example", "els => els.map((e) => e.textContent)")
    assert examples == ["אני רוצה רשימת תבליטים של עיקרי המסמך", "סכם לי את המסמך בשפה פשוטה, אני לא מתכנת",
                        "סכם לי את המסמך בעברית"]
    names = page.eval_on_selector_all(".md-summary-level-name", "els => els.map((e) => e.textContent)")
    assert names == ["תמציתי", "מאוזן (מומלץ)", "מפורט"]
    assert page.text_content(".md-summary-lead") == "בקש מהסוכן סיכום של המסמך."
    assert site.errors == []


def test_examples_add_to_the_field_and_the_level_is_put_in_and_replaced(site):
    page = site.open()
    open_dialog(page)
    page.fill(".md-summary-instructions", "שלי")

    page.click(".md-summary-example >> nth=0")
    page.click(".md-summary-example >> nth=0")
    choose(page, "balanced")
    assert state(page)["instructions"] == f"שלי\nאני רוצה רשימת תבליטים של עיקרי המסמך\n{BALANCED}"

    choose(page, "detailed")
    s = state(page)
    assert s["instructions"] == f"שלי\nאני רוצה רשימת תבליטים של עיקרי המסמך\n{DETAILED}"
    assert s["level"] == "detailed"


def test_without_a_level_nothing_is_sent(site):
    page = site.open()
    open_dialog(page)
    page.fill(".md-summary-instructions", "סכם")

    run(page)

    assert state(page)["status"] == "בחרו רמת פירוט."
    assert site.requests == []


def test_the_summary_is_shown_as_markdown_after_mesakem(site):
    page = site.open()
    open_dialog(page)
    choose(page, "balanced")
    site.hold = True

    run(page)
    poll(page, "() => document.querySelector('.md-summary-status').classList.contains('is-thinking')", "מסכם")
    s = state(page)
    assert s["running"] and "מסכם" in s["status"]
    assert site.requests == [{"instructions": BALANCED, "level": "balanced"}]
    site.hold = False
    site.release()
    summarized(page)

    s = state(page)
    assert s["resultShown"] and not s["running"] and s["status"] == ""
    output = page.locator(".md-summary-output")
    assert output.locator("h2").text_content() == "עיקרי המסמך"
    assert output.locator("li").count() == 2 and output.locator("strong").text_content() == "ראשונה"
    assert output.locator(".header-anchor").count() == 0
    assert output.evaluate("o => [...o.querySelectorAll('[id]')].map((e) => e.id)") == ["md-summary-עיקרי-המסמך"]
    assert output.locator("[tabindex]").count() == 0
    assert output.locator("[data-source-line]").count() == 0
    # התגיות נושאות את המזהה שנגזר מהמסמך (``boundary_id`` ב-``services/llm_document.py``).
    from services import llm_document

    tag = llm_document.boundary_id(DOCUMENT)
    assert site.sent[0].endswith(f"<instructions-{tag}>\n{BALANCED}\n</instructions-{tag}>")


def test_html_the_model_writes_is_text_and_runs_nothing(site):
    site.summary = 'שלום <img src="x" onerror="window.__pwned = 1"> <script>window.__pwned = 2</script>'
    page = site.open()
    open_dialog(page)
    choose(page, "concise")

    run(page)
    summarized(page)

    output = page.locator(".md-summary-output")
    assert output.locator("img").count() == 0 and output.locator("script").count() == 0
    # ``typographer`` של העמוד הופך את המירכאות לטיפוגרפיות — הטקסט מוצג, עם המירכאות שלו.
    assert "<img src=" in output.text_content() and "<script>" in output.text_content()
    assert page.evaluate("() => window.__pwned") is None


def test_an_image_the_model_writes_is_not_loaded_and_its_text_is_shown(site):
    """תמונה בסיכום לא נטענת: לא בקשה לאתר אחר (עם טקסט בכתובת), ולא בקשה עם העוגיות לנתיב של האתר. במקומה — הטקסט
    החלופי שלה (``imagePlaceholder`` ב-``md-summary.js``)."""
    site.summary = ("## עיקרי הדברים\n\n![חתול ישן](https://images.example.test/cat.png?d=secret)\n\n"
                    "טקסט ![](/api/logout-probe) סוף")
    page = site.open()
    open_dialog(page)
    choose(page, "concise")

    run(page)
    summarized(page)
    page.wait_for_timeout(300)

    output = page.locator(".md-summary-output")
    assert output.locator("img").count() == 0
    placeholders = [t.strip() for t in output.locator(".md-summary-image").all_text_contents()]
    assert placeholders == ["[תמונה: חתול ישן]", "[תמונה]"]
    assert not [u for u in site.urls if "images.example.test" in u or "logout-probe" in u]


def test_footnotes_in_the_summary_lead_inside_the_summary(site):
    """הערת שוליים בסיכום: הקישור מוביל להערה שבסיכום והחזרה לקישור — בתוך החלון, בלי לשנות את הכתובת של העמוד — גם
    כשבמסמך שמאחור יש הערה באותו מספר (``fn1``). המזהים של הסיכום מקבלים קידומת (``ID_PREFIX`` ב-``md-summary.js``)."""
    filler = "\n\n".join(f"פסקה {i} של הסיכום." for i in range(40))
    site.summary = f"עיקר ראשון[^1].\n\n{filler}\n\n[^1]: הערה של הסיכום."
    page = site.open(site.add_file(text="# מסמך\n\nטקסט עם הערה[^1].\n\n[^1]: הערה של המסמך.\n"))
    open_dialog(page)
    choose(page, "concise")
    run(page)
    summarized(page)
    url = page.url

    ids = page.evaluate("""() => ({
      summary: [...document.querySelectorAll('.md-summary-output [id]')].map((e) => e.id),
      page: document.querySelectorAll('[id="fn1"]').length,
      ref: document.querySelector('.md-summary-output .footnote-ref a').getAttribute('href'),
    })""")
    assert ids == {"summary": ["md-summary-fnref1", "md-summary-fn1"], "page": 1, "ref": "#md-summary-fn1"}

    page.click(".md-summary-output .footnote-ref a")
    landed = page.evaluate("""() => { const el = document.activeElement;
      const body = document.querySelector('.agent-dialog-body').getBoundingClientRect();
      const r = el.getBoundingClientRect();
      // פיקסל אחד של סובלנות: היישור לקצה (``block: 'nearest'``) נוחת על שבר של פיקסל.
      return {id: el.id, visible: r.top >= body.top - 1 && r.bottom <= body.bottom + 1,
              scrolled: document.querySelector('.agent-dialog-body').scrollTop > 0}; }""")
    assert landed == {"id": "md-summary-fn1", "visible": True, "scrolled": True}

    page.click(".md-summary-output .footnote-backref")
    assert page.evaluate("() => document.activeElement.id") == "md-summary-fnref1"
    assert page.url == url and page.evaluate("() => document.getElementById('mdSummaryDialog').open") is True


def test_summary_ids_never_repeat_an_id_of_the_document(site):
    """כותרת במסמך בשם "md-summary-overview" מקבלת את המזהה ``md-summary-overview`` — בדיוק מה שכותרת "overview" בסיכום
    הייתה מקבלת עם קידומת קבועה. הקידומת נבחרת כך שאף מזהה בעמוד אינו מתחיל בה (``idPrefix`` ב-``md-summary.js``): אין
    בעמוד שני מזהים זהים, ``getElementById`` מוצא את הכותרת של המסמך, והערת השוליים של הסיכום מובילה אל הסיכום."""
    site.summary = "## overview\n\nעיקר[^1].\n\n[^1]: הערה של הסיכום."
    page = site.open(site.add_file(text="# md-summary-overview\n\nטקסט.\n"))
    open_dialog(page)
    choose(page, "concise")
    run(page)
    summarized(page)

    ids = page.evaluate("""() => {
      const all = [...document.querySelectorAll('[id]')].map((e) => e.id);
      return {duplicates: all.filter((id, i) => all.indexOf(id) !== i),
              summary: [...document.querySelectorAll('.md-summary-output [id]')].map((e) => e.id),
              heading: !!document.getElementById('md-summary-overview').closest('#md-content')};
    }""")
    assert ids == {"duplicates": [], "heading": True,
                   "summary": ["md-summary-1-overview", "md-summary-1-fnref1", "md-summary-1-fn1"]}

    page.click(".md-summary-output .footnote-ref a")
    assert page.evaluate("() => document.activeElement.id") == "md-summary-1-fn1"


def test_copy_copies_the_markdown_source(site):
    page = site.open()
    open_dialog(page)
    choose(page, "balanced")
    run(page)
    summarized(page)

    page.click("[data-summary-action='copy']")

    poll(page, "() => document.querySelector('.md-summary-result-status').textContent === 'הסיכום הועתק.'", "הועתק")
    assert page.evaluate("() => navigator.clipboard.readText()") == SUMMARY


# ---------------------------------------------------------------------------
# שמירה כפתק
# ---------------------------------------------------------------------------


def _saved(page):
    poll(page, """() => {
      const b = document.querySelector("[data-summary-action='save']");
      const st = document.querySelector('.md-summary-result-status');
      return b.textContent === 'נשמר ✓' || !st.hidden;
    }""", "השמירה הסתיימה")


def _save(page):
    page.click("[data-summary-action='save']")
    _saved(page)
    return state(page)


def _summary_and_save(page, site, summary=None):
    """סיכום חדש, ושמירה שלו כפתק. ``summary`` — הטקסט שהמודל המדומה מחזיר, או מה שכבר מוגדר."""
    if summary is not None:
        site.summary = summary
    run(page)
    summarized(page)
    return _save(page)


#: הפתק בעמוד, לפי המזהה שלו: השם והגוף שבשדות שלו, והאם הוא גלוי — האלמנט במרכז שלו הוא הפתק או מה שבתוכו, כלומר
#: שום דבר אינו מצויר מעליו.
NOTE_ON_PAGE_JS = """(id) => {
  const els = document.querySelectorAll(`.sticky-note[data-note-id="${id}"]`);
  if (!els.length) return null;
  const el = els[0];
  const r = el.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + Math.min(r.height / 2, 40));
  return {
    count: els.length,
    title: el.querySelector('.sticky-note-title').value,
    content: el.querySelector('.sticky-note-content').value,
    inViewport: r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight && r.right <= innerWidth,
    onTop: !!hit && el.contains(hit),
  };
}"""


def note_on_page(page, note_id):
    return page.evaluate(NOTE_ON_PAGE_JS, str(note_id))


def close_dialog(page):
    page.click("[data-agent-dialog-close]")
    poll(page, "() => !document.getElementById('mdSummaryDialog').open", "החלון נסגר")


def test_save_as_note_creates_a_note_on_the_document_and_shows_it_at_once(site):
    """הפתק נוצר על הקובץ שמוצג, בנתיב של פתק על קובץ, בשם "סיכום" ועם הסיכום בלבד — ונכנס לעמוד מיד, בלי רענון."""
    file_id = site.add_file()
    page = site.open(file_id)
    open_dialog(page)
    choose(page, "balanced")
    run(page)
    summarized(page)

    s = _save(page)

    assert s["save"] == {"hidden": False, "text": "נשמר ✓", "disabled": True}, s["resultStatus"]
    [note] = notes(site)
    assert note["user_id"] == PREMIUM and note["file_id"] == str(file_id) and "board_id" not in note
    # השיוך לפי שם הקובץ (``_resolve_scope``), ולכן הפתק נשאר על המסמך גם אחרי שמירה שיוצרת ``_id`` חדש.
    assert note["file_name"] == "doc.md" and note["scope_id"]
    assert note["title"] == "סיכום" and note_body(note) == SUMMARY
    shown = note_on_page(page, note["_id"])
    assert shown and (shown["count"], shown["title"], shown["content"]) == (1, "סיכום", SUMMARY), shown

    # לחיצה נוספת — כמו אצבע שנוגעת שוב. ``page.click`` מסרב ללחוץ על ``aria-disabled``, ולכן הלחיצה נשלחת לאלמנט.
    page.dispatch_event("[data-summary-action='save']", "click")
    page.wait_for_timeout(300)
    assert len(notes(site)) == 1
    assert site.errors == []


def test_the_note_is_born_where_a_note_from_plus_is_born_and_shows_once_the_dialog_closes(site):
    """המקום, הגודל, הצבע ומצב המיקום — כמו פתק מ-➕ באותו עמוד (``createNote`` של מנהל הפתקים, אותו מסלול). כשהחלון
    נסגר הפתק בתוך המסך, ושום דבר אינו מצויר מעליו."""
    page = site.open()
    open_dialog(page)
    choose(page, "balanced")
    run(page)
    summarized(page)
    _save(page)
    close_dialog(page)
    [summary_note] = notes(site)

    shown = note_on_page(page, summary_note["_id"])
    assert shown["inViewport"] and shown["onTop"], shown

    page.click(".sticky-note-fab")
    poll(page, "() => document.querySelectorAll('.sticky-note').length === 2", "הפתק מ-➕ נוצר")
    [plus_note] = [n for n in notes(site) if n["_id"] != summary_note["_id"]]
    fields = ("position_x", "position_y", "width", "height", "color", "anchor_id", "line_start")
    assert {k: summary_note.get(k) for k in fields} == {k: plus_note.get(k) for k in fields}
    assert "title" not in plus_note, "בקרה: הפתק השני הוא פתק ריק מ-➕"


def test_two_clicks_in_the_same_moment_save_one_note(site):
    """שתי לחיצות באותו רגע, לפני שהשמירה הראשונה חזרה — הכפתור כבר במצב "שומר", והשנייה לא יוצרת פתק."""
    page = site.open()
    open_dialog(page)
    choose(page, "balanced")
    run(page)
    summarized(page)

    page.evaluate("() => { const b = document.querySelector(\"[data-summary-action='save']\"); b.click(); b.click(); }")
    _saved(page)
    page.wait_for_timeout(300)

    assert [n["title"] for n in notes(site)] == ["סיכום"]


def test_a_second_summary_saves_a_second_note_with_the_same_name(site):
    """לפתקים על קובץ אין שם ייחודי, ולכן סיכום שני נשמר גם הוא בשם "סיכום", בלי מספור (החלטת המשתמש מ-13.12.2026)."""
    page = site.open()
    open_dialog(page)
    choose(page, "balanced")
    _summary_and_save(page, site)

    assert state(page)["save"]["text"] == "נשמר ✓"
    second = "## סיכום שני\n\nבניסוח אחר."
    s = _summary_and_save(page, site, second)

    assert s["save"]["text"] == "נשמר ✓", s["resultStatus"]
    assert [(n["title"], note_body(n)) for n in notes(site)] == [("סיכום", SUMMARY), ("סיכום", second)]
    assert page.evaluate("() => document.querySelectorAll('.sticky-note').length") == 2


def test_a_save_whose_answer_was_lost_saves_again_on_the_next_click(site):
    """הפתק נשמר בשרת והתשובה אבדה: הכפתור חוזר ל"שמור כפתק" עם הודעה, ולחיצה נוספת יוצרת פתק שני. אין הגנה מפני פתק
    כפול — מקרה קצה, ופתק כפול נמחק בלחיצה (החלטת המשתמש מ-13.12.2026)."""
    page = site.open()
    open_dialog(page)
    choose(page, "balanced")
    site.lose_note_answer = True

    s = _summary_and_save(page, site)
    assert s["save"]["text"] == "שמור כפתק" and s["resultStatus"] == "אין חיבור לשרת. בדקו את החיבור ונסו שוב."
    assert len(notes(site)) == 1

    assert _save(page)["save"]["text"] == "נשמר ✓"
    assert [n["title"] for n in notes(site)] == ["סיכום", "סיכום"]


def test_a_large_file_gets_a_note_on_the_document_too(site):
    """קובץ של ``large_files``: אותו נתיב ואותו פתק. ``_resolve_scope`` מחפש את השם רק ב-``code_snippets``, ולכן הפתק
    קשור ל-``_id`` של הקובץ, בלי ``scope_id`` — כמו פתק ידני על קובץ גדול."""
    file_id = site.add_file(name="big.md", large=True)
    page = site.open(file_id)
    open_dialog(page)
    choose(page, "concise")

    s = _summary_and_save(page, site)

    assert s["save"]["text"] == "נשמר ✓", s["resultStatus"]
    [note] = notes(site)
    assert note["file_id"] == str(file_id) and "scope_id" not in note and "board_id" not in note
    assert note["title"] == "סיכום" and note_body(note) == SUMMARY
    assert note_on_page(page, note["_id"])["count"] == 1


# ---------------------------------------------------------------------------
# ארוך יותר / קצר יותר, סגירה, ושגיאות
# ---------------------------------------------------------------------------


def test_longer_sends_the_next_level_sentence_in_place_of_the_previous_one(site):
    page = site.open()
    open_dialog(page)
    page.fill(".md-summary-instructions", "בעברית")
    choose(page, "balanced")
    run(page)
    summarized(page)
    s = state(page)
    assert not s["longer"]["hidden"] and not s["shorter"]["hidden"]

    page.click("[data-summary-action='longer']")
    summarized(page)

    assert site.requests[-1] == {"instructions": f"בעברית\n{DETAILED}", "level": "detailed"}
    s = state(page)
    assert s["level"] == "detailed" and s["instructions"] == f"בעברית\n{DETAILED}"
    assert s["longer"]["hidden"] and not s["shorter"]["hidden"]

    page.click("[data-summary-action='shorter']")
    summarized(page)
    page.click("[data-summary-action='shorter']")
    summarized(page)
    assert site.requests[-1] == {"instructions": f"בעברית\n{CONCISE}", "level": "concise"}
    assert state(page)["shorter"]["hidden"]


def test_closing_while_it_runs_cancels_and_reopening_starts_empty(site):
    page = site.open()
    open_dialog(page)
    page.fill(".md-summary-instructions", "סכם")
    choose(page, "balanced")
    site.hold = True
    run(page)
    poll(page, "() => document.querySelector('.md-summary-status').classList.contains('is-thinking')", "מסכם")

    page.click(".agent-dialog-close")
    assert page.evaluate("() => document.getElementById('mdSummaryDialog').open") is False
    assert page.evaluate("() => document.activeElement.id") == "mdSummaryBtn"
    site.hold = False
    site.release()
    page.wait_for_timeout(300)
    open_dialog(page)

    s = state(page)
    assert s["instructions"] == "" and s["level"] is None and not s["resultShown"] and s["status"] == ""
    assert not s["running"]


def test_closing_after_the_summary_keeps_it_and_escape_closes(site):
    page = site.open()
    open_dialog(page)
    choose(page, "balanced")
    run(page)
    summarized(page)

    page.keyboard.press("Escape")
    assert page.evaluate("() => document.getElementById('mdSummaryDialog').open") is False
    open_dialog(page)

    s = state(page)
    assert s["resultShown"] and s["level"] == "balanced" and s["instructions"] == BALANCED


def test_a_summary_the_model_did_not_finish_shows_a_message_and_no_summary(site):
    site.finish = "length"
    page = site.open()
    open_dialog(page)
    choose(page, "detailed")

    run(page)
    summarized(page)

    s = state(page)
    assert not s["resultShown"] and s["status"] == "המודל לא סיים את הסיכום, והוא נקטע באמצע. בקשו סיכום קצר יותר."


# ---------------------------------------------------------------------------
# פריסה, מסך מלא וניגודיות
# ---------------------------------------------------------------------------


def test_the_dialog_is_shown_above_the_fullscreen_card(site):
    """"מסך מלא" הוא Fullscreen API על ``#mdCard``. ``showModal`` מכניס את החלון לשכבה העליונה, ולכן הוא מצויר מעל
    הכרטיס: הנקודה שבמרכז החלון היא החלון."""
    page = site.open()
    page.click("#mdFullscreenBtn2")
    poll(page, "() => document.fullscreenElement === document.getElementById('mdCard')", "הכרטיס במסך מלא")

    open_dialog(page)

    hit = page.evaluate("""() => { const d = document.getElementById('mdSummaryDialog').getBoundingClientRect();
      const el = document.elementFromPoint(d.left + d.width / 2, d.top + 40);
      return !!el && !!el.closest('#mdSummaryDialog'); }""")
    assert hit is True


@pytest.mark.parametrize("width", [380, 800])
def test_the_dialog_fits_the_screen_and_scrolls_inside(site, width):
    """בטלפון ובטאבלט החלון בתוך המסך, וכשהסיכום ארוך הגוף נגלל בתוכו ולא חותך תוכן (H7)."""
    site.summary = "\n\n".join(f"פסקה מספר {i} של סיכום ארוך." for i in range(60))
    page = site.open(viewport={"width": width, "height": 700})
    open_dialog(page)
    choose(page, "detailed")
    run(page)
    summarized(page)

    box = page.evaluate("""() => { const r = document.getElementById('mdSummaryDialog').getBoundingClientRect();
      const b = document.querySelector('.agent-dialog-body');
      return {left: r.left, right: r.right, top: r.top, bottom: r.bottom, vw: innerWidth, vh: innerHeight,
              scrolls: b.scrollHeight > b.clientHeight, overflowY: getComputedStyle(b).overflowY}; }""")
    assert 0 <= box["left"] and box["right"] <= box["vw"] and 0 <= box["top"] and box["bottom"] <= box["vh"], box
    assert box["scrolls"] and box["overflowY"] == "auto"
    page.evaluate("() => { const b = document.querySelector('.agent-dialog-body'); b.scrollTop = b.scrollHeight; }")
    last_visible = page.evaluate("""() => { const b = document.querySelector('.agent-dialog-body').getBoundingClientRect();
      const a = document.querySelector("[data-summary-action='copy']").getBoundingClientRect();
      return a.top >= b.top && a.bottom <= b.bottom; }""")
    assert last_visible is True


#: יחס הניגודיות (WCAG) בין צבע הטקסט של ``selector`` לרקע הראשון שאינו שקוף מעליו. הצבעים מומרים ל-RGB דרך ``canvas``:
#: ``getComputedStyle`` מחזיר צבע שנגזר ב-``color-mix`` בצורה ``color(srgb ...)``, ובאמצע מעבר — ב-``oklab(...)``.
CONTRAST_JS = """(selector) => {
  const ctx = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  const rgba = (c) => { ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = '#000'; ctx.fillStyle = c; ctx.fillRect(0, 0, 1, 1);
    return [...ctx.getImageData(0, 0, 1, 1).data]; };
  const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const el = document.querySelector(selector);
  let bgEl = el; let bg = rgba(getComputedStyle(bgEl).backgroundColor);
  while (bg[3] === 0 && bgEl.parentElement) { bgEl = bgEl.parentElement; bg = rgba(getComputedStyle(bgEl).backgroundColor); }
  return ratio(rgba(getComputedStyle(el).color), bg);
}"""

#: אין מעבר או אנימציה שעוד רצים בחלון: ``dark-mode.css`` מגדיר ``transition`` של צבעים על כל אלמנט בערכות הכהות, ומדידה
#: באמצע מעבר קוראת צבע ביניים.
SETTLED_JS = """() => !document.getAnimations().some((a) => a.playState === 'running' && a.effect && a.effect.target
  && document.getElementById('mdSummaryDialog').contains(a.effect.target))"""


#: כל הערכות המובנות — מהרשימה שבוחר הערכות מציג (``BUILTIN_THEMES`` ב-``services/shared_theme_service.py``), ולא
#: מרשימה מוקלדת שהייתה מפספסת ערכה שתתווסף.
BUILTIN_THEME_IDS = [theme["id"] for theme in BUILTIN_THEMES]


@pytest.mark.parametrize("theme", BUILTIN_THEME_IDS)
def test_the_text_on_the_paper_reads_in_every_theme(site, theme):
    page = site.open()
    page.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", theme)
    open_dialog(page)
    choose(page, "balanced")
    run(page)
    summarized(page)

    page.mouse.move(0, 0)
    poll(page, SETTLED_JS, "המעברים בחלון נגמרו")
    for selector in (".md-summary-lead", ".md-summary-level-hint", ".md-summary-run", ".md-summary-output li",
                     "[data-summary-action='save']", ".md-summary-example"):
        ratio = page.evaluate(CONTRAST_JS, selector)
        assert ratio >= 4.5, (theme, selector, round(ratio, 2))


def test_the_dialog_takes_its_colours_from_the_paper_of_the_document(site):
    """לכרטיס המסמך יכולה להיות ערכה משלו (``data-md-doc-theme``), והנייר מוצהר שוב עליו. החלון בתוך הכרטיס, ולכן הצבעים שלו
    הם של הנייר הזה — ולא של ערכת הממשק, כמו שהיה קורה אילו נגזרו על השורש."""
    page = site.open()
    page.evaluate("""() => {
      const paint = (el, bg, ink) => { el.style.setProperty('--bg-primary', bg); el.style.setProperty('--text-primary', ink); };
      document.documentElement.setAttribute('data-theme', 'custom');
      paint(document.documentElement, '#101010', '#eeeeee');
      const card = document.getElementById('mdCard');
      card.setAttribute('data-md-doc-theme', 'x');
      paint(card, '#fff0d0', '#302010');
    }""")
    open_dialog(page)
    poll(page, SETTLED_JS, "המעברים בחלון נגמרו")
    colours = page.evaluate("""() => {
      const read = (s) => { const c = getComputedStyle(document.querySelector(s)); return [c.backgroundColor, c.color]; };
      return {dialog: read('#mdSummaryDialog'), run: read('.md-summary-run')};
    }""")
    assert colours == {"dialog": ["rgb(255, 240, 208)", "rgb(48, 32, 16)"],
                       "run": ["rgb(48, 32, 16)", "rgb(255, 240, 208)"]}, colours


def test_while_summarizing_the_dots_are_off_the_word(site):
    page = site.open()
    open_dialog(page)
    choose(page, "balanced")
    site.hold = True
    run(page)
    poll(page, "() => document.querySelector('.md-summary-status').classList.contains('is-thinking')", "מסכם")
    gap = page.evaluate("""() => {
      const box = (s) => document.querySelector('.md-summary-status ' + s).getBoundingClientRect();
      return box('.agent-thinking-label').left - box('.agent-thinking-dots').right;
    }""")
    assert abs(gap - 8) < 1, gap
    site.hold = False
    site.release()
    summarized(page)


def test_the_buttons_of_the_dialog_keep_the_sizes_of_the_shared_shell(site):
    """"תעשה סדר" משתמש באותה מעטפת עם מידות משלו (``editor-tidy.css``), והן לא מגיעות לכאן."""
    page = site.open()
    open_dialog(page)
    choose(page, "balanced")
    run(page)
    summarized(page)
    page.mouse.move(0, 0)
    page.evaluate("() => document.activeElement.blur()")
    poll(page, SETTLED_JS, "המעברים בחלון נגמרו")
    looks = page.evaluate("""() => {
      const read = (s) => { const c = getComputedStyle(document.querySelector(s)); return [c.fontSize, c.fontWeight, c.padding, c.minHeight]; };
      const [ink, paper] = [getComputedStyle(document.getElementById('mdSummaryDialog')).color,
        getComputedStyle(document.getElementById('mdSummaryDialog')).backgroundColor];
      const fill = (s) => getComputedStyle(document.querySelector(s)).backgroundColor;
      return {run: read('.md-summary-run'), copy: read("[data-summary-action='copy']"), runIsInk: fill('.md-summary-run') === ink,
              copyIsQuiet: ![ink, paper, 'rgba(0, 0, 0, 0)'].includes(fill("[data-summary-action='copy']"))};
    }""")
    size = ["16px", "600", "8px 16px"]
    assert looks["run"][:3] == size and looks["copy"][:3] == size, looks
    assert looks["runIsInk"] and looks["copyIsQuiet"], looks


def test_a_rate_limit_says_so_on_the_summary_and_on_the_note(site):
    """429 מוצג כמגבלת הבקשות, גם כשה-``error`` שבתשובה אינו קוד של הנתיב: ``rate_limit_exceeded`` של המגבלה הגורפת,
    ו-``Rate limited`` של נתיבי הפתקים."""
    page = site.open()
    open_dialog(page)
    choose(page, "balanced")
    site.limited["file"] = {"ok": False, "error": "rate_limit_exceeded", "message": "too many"}

    run(page)
    summarized(page)
    assert state(page)["status"] == "הגעתם למגבלת הבקשות. נסו שוב מאוחר יותר."

    site.limited.clear()
    run(page)
    summarized(page)
    site.limited["sticky-notes"] = {"ok": False, "error": "Rate limited"}
    page.click("[data-summary-action='save']")
    _saved(page)

    s = state(page)
    assert s["save"]["text"] == "שמור כפתק" and s["resultStatus"] == "הגעתם למגבלת הבקשות. נסו שוב מאוחר יותר."
    assert notes(site) == []
