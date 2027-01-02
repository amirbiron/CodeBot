"""התיאור של קובץ בדפדפן אמיתי: התיבה בארבעת המקומות שעורכים בהם, והתצוגה בעמוד הקובץ ובכרטיס.

**למה דפדפן.** הדבקה, הרכבה של מקלדת (``insertCompositionText``) ו-``maxlength`` קיימים רק בדפדפן; ``input`` מול
``textarea`` הוא מה שמחק ירידות שורה; ו"נחתך או לא" היא שאלה על הפריסה. השרת נבדק ב-``tests/test_file_description_forms.py``
וב-``tests/test_file_description_quick_update_mongo.py``, והלוגיקה של התיבה בלי דפדפן — ב-``tests/description-field.test.js``.

דורש כרומיום ומונגו (``wired_mongo``), ולכן מדולג ב-CI. הרצה מקומית — ``docs/testing.rst``, "בדיקות דפדפן, ותקרת הזמן".

**לא נבדק כאן:** מקלדת של אנדרואיד אמיתי. ההרכבה מודמית ב-CDP (``Input.imeSetComposition``) בכרומיום של דסקטופ.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from bson import ObjectId

pytest.importorskip("playwright")

from playwright.sync_api import sync_playwright  # noqa: E402

from _browser_harness import poll  # noqa: E402

from file_description import DESCRIPTION_SET_AT_VERSION_FIELD, FILE_DESCRIPTION_MAX_CHARS as MAX  # noqa: E402

#: ``admin_live_server`` בונה session למשתמש 1, ולכן הקבצים שלו.
USER_ID = 1
STAMP = datetime(2019, 3, 7, 9, 15, tzinfo=timezone.utc)
TABLET = {"width": 1472, "height": 920}
TABLET_PORTRAIT = {"width": 920, "height": 1472}
PHONE = {"width": 390, "height": 844}
LONG_TEXT = "\n".join(f"שורה {i}: " + "מילים של תיאור " * 6 for i in range(1, 9))


@pytest.fixture
def db(wired_mongo):
    db = wired_mongo.get_db()
    db.code_snippets.delete_many({})
    db.large_files.delete_many({})
    return db


@pytest.fixture
def insert(db):
    def _insert(description="", **overrides):
        oid = ObjectId()
        db.code_snippets.insert_one({
            "_id": oid, "user_id": USER_ID, "file_name": "demo.py", "code": "print('hi')\n",
            "programming_language": "python", "version": 3, "is_active": True, "created_at": STAMP, "updated_at": STAMP,
            "description": description, DESCRIPTION_SET_AT_VERSION_FIELD: 1, "tags": [], **overrides})
        return str(oid)
    return _insert


@pytest.fixture
def new_page(admin_live_server, chromium_executable):
    """``new_page(path, viewport)`` — עמוד אמיתי של המשתמש. הדפדפן אחד לכל הבדיקה."""
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=chromium_executable) if chromium_executable else pw.chromium.launch()
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"אין Chromium זמין: {exc}")

        def _open(path, viewport=TABLET):
            phone = viewport["width"] < 768
            context = browser.new_context(viewport=viewport, locale="he-IL", has_touch=phone, is_mobile=phone)
            context.add_cookies([{"name": "session", "value": admin_live_server.session_cookie,
                                  "domain": "127.0.0.1", "path": "/"}])
            page = context.new_page()
            page.goto(f"{admin_live_server.base_url}{path}", wait_until="domcontentloaded")
            return page

        with browser:
            yield _open


# ---------------------------------------------------------------------------
# התיבה
# ---------------------------------------------------------------------------


def _open_edit(new_page, insert):
    page = new_page(f"/edit/{insert()}")
    return page, "#fileDescriptionInput"


def _open_upload(new_page, insert):
    return new_page("/upload"), "#fileDescriptionInput"


def _open_dialog(new_page, insert):
    page = new_page(f"/file/{insert()}")
    _tap_menu_description(page)
    return page, "#descModalTextarea"


def _open_quick_edit(new_page, insert):
    insert()
    page = new_page("/dashboard")
    _open_quick_edit_modal(page)
    return page, "#quickEditDescription"


def _tap_menu_description(page):
    page.click("#fileActionsMenuButton")
    page.click("[data-menu-action='description']")
    poll(page, "() => !document.getElementById('editDescriptionModal').hidden", "החלון נפתח")


def _open_quick_edit_modal(page):
    page.click("[data-action='quick-edit']")
    poll(page, "() => !document.getElementById('attentionQuickEditModal').hidden", "העריכה המהירה נפתחה")


class _Box:
    """התיבה כמו שהמשתמש מפעיל אותה, והמצב שהיא מציגה."""

    def __init__(self, page, selector):
        self.page, self.selector = page, selector
        self.cdp = page.context.new_cdp_session(page)
        # ``maxlength`` יורד כשהסקריפט לקח את האכיפה. עד אז הדפדפן עוד חותך.
        poll(page, "(s) => !document.querySelector(s).hasAttribute('maxlength')", "התיבה מחווטת", selector)

    def set(self, text, start=None, end=None):
        """תוכן התחלתי, והבחירה (ברירת מחדל: הסמן בסוף)."""
        self.page.evaluate(
            """([s, text, a, b]) => { const t = document.querySelector(s); t.value = text;
                t.dispatchEvent(new Event('input', { bubbles: true })); t.focus();
                t.setSelectionRange(a ?? t.value.length, b ?? a ?? t.value.length); }""",
            [self.selector, text, start, end])

    def paste(self, text):
        """הדבקה אמיתית, Ctrl+V מהלוח של הדפדפן."""
        self.page.evaluate(
            """([s, text]) => { const t = document.querySelector(s), a = t.selectionStart, b = t.selectionEnd;
                const src = document.createElement('textarea'); src.value = text; t.parentNode.append(src);
                src.select(); document.execCommand('copy'); src.remove(); t.focus(); t.setSelectionRange(a, b); }""",
            [self.selector, text])
        self.page.keyboard.press("Control+V")

    def insert_text(self, text):
        """הלוח של המקלדת: הטקסט נכנס כ-``insertText``, בלי אירוע ``paste``."""
        self.cdp.send("Input.insertText", {"text": text})

    def compose(self, text):
        """הרכבה: ``insertCompositionText``, שאי אפשר לבטל."""
        self.cdp.send("Input.imeSetComposition", {"text": text, "selectionStart": len(text), "selectionEnd": len(text)})

    def state(self):
        return self.page.evaluate(
            """(s) => { const t = document.querySelector(s), box = t.closest('[data-description-field]');
                const r = box.querySelector('[data-description-refusal]');
                return { value: t.value, caret: [t.selectionStart, t.selectionEnd],
                         count: box.querySelector('.description-field__count').textContent,
                         message: r.hidden ? null : r.textContent, seen: r.getClientRects().length > 0 }; }""",
            self.selector)


@pytest.fixture(params=[_open_edit, _open_upload, _open_dialog, _open_quick_edit],
                ids=["edit", "upload", "dialog", "quick_edit"])
def box(request, new_page, insert):
    return _Box(*request.param(new_page, insert))


def _refused(state, before, reached):
    assert state["value"] == before, "משהו נכנס לתיבה"
    assert state["seen"] and f"{reached:,}" in state["message"] and f"{MAX:,}" in state["message"], state
    assert state["count"] == f"{len(before):,}/{MAX:,}"


@pytest.mark.parametrize("how", ["paste", "insert_text", "compose"])
def test_text_that_does_not_fit_whole_does_not_enter(box, how):
    before = "א" * (MAX - 10)
    enter = getattr(box, how)

    box.set(before)
    enter("ב" * 11)
    _refused(box.state(), before, MAX + 1)

    # עד התקרה בדיוק — נכנס, וההודעה הקודמת יורדת.
    box.set(before)
    enter("ב" * 10)
    state = box.state()
    assert state["value"] == before + "ב" * 10 and state["message"] is None
    assert state["count"] == f"{MAX:,}/{MAX:,}"


@pytest.mark.parametrize("how", ["paste", "insert_text", "compose"])
def test_replacing_a_selection_is_counted_after_the_replacement(box, how):
    before = "א" * MAX
    box.set(before, 0, 20)
    getattr(box, how)("ב" * 20)
    assert box.state()["value"] == "ב" * 20 + "א" * (MAX - 20)

    box.set(before, 0, 20)
    getattr(box, how)("ב" * 21)
    _refused(box.state(), before, MAX + 1)


@pytest.mark.parametrize("how", ["paste", "insert_text", "compose"])
def test_undo_still_works_after_refused_text(box, how):
    """ערך שנכתב מקוד מוחק את ההיסטוריה של "בטל", ולכן הדבקה מבוטלת מראש והרכבה מוחזרת כעריכה.
    הטקסט שנדחה לא חוזר לתיבה, לא ב"בטל" ולא ב"בצע שוב"."""
    box.set("")
    box.page.keyboard.type("שלום")
    getattr(box, how)("ב" * MAX)
    _refused(box.state(), "שלום", MAX + 4)

    seen = []
    for key in ["Control+Z"] * 6 + ["Control+Shift+Z"] * 6:
        box.page.keyboard.press(key)
        seen.append(box.state()["value"])
    assert seen[5] == "" and seen[11] == "שלום", seen
    assert all("ב" not in value for value in seen), seen


def test_undo_stops_at_a_text_that_was_refused_before_the_box_was_filled_again(box):
    """תיאור ישן שארוך מהתקרה יכול להיות בדיוק מה שנדחה קודם. אחרי מילוי מחדש זה צעד רגיל של "בטל"."""
    box.set("")
    box.compose("א" * (MAX + 1))
    _refused(box.state(), "", MAX + 1)

    box.set("א" * (MAX + 2))
    for key in ("Backspace", "ArrowLeft", "Backspace"):  # תזוזת הסמן מפרידה בין שתי המחיקות בהיסטוריה
        box.page.keyboard.press(key)
    assert len(box.state()["value"]) == MAX
    box.page.keyboard.press("Control+Z")
    assert len(box.state()["value"]) == MAX + 1


def test_the_box_has_a_name_and_the_count_is_read_once_typing_stops(box):
    """לקורא מסך: לכל תיבה יש שם שאינו ה-placeholder, והמונה מוקרא פעם אחת ולא אחרי כל תו."""
    name = box.page.evaluate(
        """(s) => { const t = document.querySelector(s), by = t.getAttribute('aria-labelledby');
            return (by ? document.getElementById(by) : t.labels[0])?.textContent.trim(); }""", box.selector)
    assert name in ("תיאור", "תיאור הקובץ")
    assert box.page.get_by_role("textbox", name=name, exact=True).count() == 1

    box.page.evaluate(
        """(s) => { const spoken = document.querySelector(s).closest('[data-description-field]').querySelector('[aria-live]');
            const size = spoken.getBoundingClientRect();
            if (size.width > 1 || size.height > 1) throw new Error('המונה לקורא מסך מוצג על המסך');
            window.__said = []; new MutationObserver(() => window.__said.push(spoken.textContent))
              .observe(spoken, { childList: true, characterData: true, subtree: true }); }""", box.selector)
    box.set("")
    box.page.keyboard.type("שלום", delay=60)
    poll(box.page, "() => window.__said.length > 0", "המונה הוקרא")
    assert box.page.evaluate("() => window.__said") == [f"4 מתוך {MAX:,} תווים"]


def test_typing_stops_at_the_ceiling_without_a_message(box):
    box.set("א" * (MAX - 1))
    box.page.keyboard.type("בגד")
    box.page.keyboard.press("Enter")
    state = box.state()
    assert state["value"] == "א" * (MAX - 1) + "ב" and state["message"] is None


def test_a_word_being_composed_stops_at_the_ceiling_and_is_not_selected(box):
    """מקלדת אנדרואיד: כל תו הוא הרכבה של כל המילה. המילה נעצרת, ומה שכבר נכתב לא מסומן — אחרת התו הבא היה מוחק אותו."""
    box.set("א" * (MAX - 2))
    for word in ("ב", "בג", "בגד"):
        box.compose(word)
    state = box.state()
    assert state["value"] == "א" * (MAX - 2) + "בג" and state["message"] is None
    assert state["caret"] == [MAX, MAX]


def test_emoji_and_line_breaks_are_counted_like_the_server(box):
    """אימוג'י הוא תו אחד גם כאן, למרות שב-``maxlength`` הוא שניים, וירידת שורה היא תו אחד."""
    text = "💫" * 10 + "\n" * 10
    box.set("א" * (MAX - 20))
    box.paste(text)
    state = box.state()
    assert state["value"] == "א" * (MAX - 20) + text
    assert state["count"] == f"{MAX:,}/{MAX:,}" and len(state["value"]) == MAX


def test_a_longer_stored_description_can_be_shortened_and_not_extended(box):
    old = "א" * (MAX + 500)
    box.set(old)
    assert box.state()["count"] == f"{MAX + 500:,}/{MAX:,}"
    box.paste("ב")
    _refused(box.state(), old, MAX + 501)
    box.page.keyboard.press("Backspace")
    assert len(box.state()["value"]) == MAX + 499

    # "בטל" מחזיר את מה שהיה, גם כשהוא ארוך מהתקרה.
    box.page.keyboard.press("Control+Z")
    assert box.state()["value"] == old


# ---------------------------------------------------------------------------
# מה נשמר
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("description", [
    "א" * 99 + " " + "ב" * 700,
    "שורה ראשונה\n\n- פריט\n" + "ב" * 300,
], ids=["space_at_100", "line_breaks"])
def test_adding_a_tag_in_quick_edit_does_not_touch_the_description(new_page, insert, db, description):
    oid = insert(description)
    page = new_page("/dashboard")
    _open_quick_edit_modal(page)
    assert page.input_value("#quickEditDescription") == description
    page.fill("#quickEditTags", "new")
    with page.expect_request("**/quick-update") as sent:
        page.click("[data-action='save-quick-edit']")
    assert sent.value.post_data_json == {"tags": "new"}
    poll(page, "() => document.getElementById('attentionQuickEditModal').hidden", "נשמר")
    stored = db.code_snippets.find_one({"_id": ObjectId(oid)})
    assert (stored["tags"], stored["description"]) == (["new"], description)


@pytest.mark.parametrize("description", ["שורה ראשונה\n\n  - פריט מוזח\nסוף 💫", "\n  ישן\r\nמאוד \n"], ids=["plain", "raw"])
def test_saving_only_the_code_keeps_the_description_to_the_letter(new_page, insert, db, description):
    page = new_page(f"/edit/{insert(description)}")
    assert page.input_value("#fileDescriptionInput") == description.replace("\r\n", "\n")
    poll(page, "() => !!(window.editorManager && window.editorManager.textarea)", "העורך עלה")
    page.evaluate("() => window.EditorPageUtils.setEditorContent('print(2)\\n', document.getElementById('codeTextarea'))")
    with page.expect_navigation(url="**/file/*"):
        page.evaluate("() => document.getElementById('editForm').requestSubmit()")
    saved = db.code_snippets.find_one({"file_name": "demo.py", "version": 4})
    assert (saved["code"], saved["description"]) == ("print(2)\n", description)
    assert saved[DESCRIPTION_SET_AT_VERSION_FIELD] == 1


def test_a_typed_description_survives_a_reload_in_the_draft(new_page, insert):
    page = new_page(f"/edit/{insert('ישן')}")
    box = _Box(page, "#fileDescriptionInput")
    poll(page, "() => document.getElementById('editDraftStatus').textContent.includes('טרם')", "הטיוטה מחווטת")
    box.set("")
    page.keyboard.insert_text("שורה חדשה\nועוד")
    poll(page, "() => document.getElementById('editDraftStatus').textContent.includes('נשמר')", "הטיוטה נשמרה")
    page.reload(wait_until="domcontentloaded")
    assert page.input_value("#fileDescriptionInput") == "ישן"
    page.click("#restoreEditDraftBtn")
    state = _Box(page, "#fileDescriptionInput").state()
    assert state["value"] == "שורה חדשה\nועוד" and state["count"] == f"14/{MAX:,}"


def test_saving_the_dialog_without_a_change_sends_nothing(new_page, insert, db):
    """החלון מציג את התיאור בלי רווחים בקצוות ועם LF. שמירה שלו כמו שהוא הייתה כותבת אותו כך ומאפסת את החותמת."""
    description = "  שורה\r\nשנייה \n"
    oid = insert(description)
    page = new_page(f"/file/{oid}")
    sent = []
    page.on("request", lambda request: sent.append(request.post_data_json) if "quick-update" in request.url else None)

    _tap_menu_description(page)
    assert page.input_value("#descModalTextarea") == "שורה\nשנייה"
    page.click("#descModalSave")
    poll(page, "() => document.getElementById('editDescriptionModal').hidden", "החלון נסגר")
    stored = db.code_snippets.find_one({"_id": ObjectId(oid)})
    assert (stored["description"], stored["updated_at"], stored[DESCRIPTION_SET_AT_VERSION_FIELD]) == (description, STAMP, 1)
    assert sent == [] and page.get_by_text("לא בוצעו שינויים").count() == 1

    # אותו חלון, עם שינוי: נשלח ונשמר. ושוב בלי שינוי — מול מה שנשמר עכשיו, ולא מול מה שהיה בטעינה.
    for text, requests in (("שורה\nשלישית", 1), ("שורה\nשלישית", 1), ("", 2)):
        _tap_menu_description(page)
        page.fill("#descModalTextarea", text)
        page.click("#descModalSave")
        poll(page, "() => document.getElementById('editDescriptionModal').hidden", "החלון נסגר")
        assert len(sent) == requests, (text, sent)
        assert db.code_snippets.find_one({"_id": ObjectId(oid)})["description"] == text


def test_the_dialog_saves_a_large_file(new_page, db):
    oid = ObjectId()
    db.large_files.insert_one({"_id": oid, "user_id": USER_ID, "file_name": "big.txt", "content": "x\n",
                               "programming_language": "text", "is_active": True, "created_at": STAMP, "updated_at": STAMP})
    page = new_page(f"/file/{oid}")
    _tap_menu_description(page)
    page.fill("#descModalTextarea", "שורה אחת\nשורה שנייה")
    page.click("#descModalSave")
    poll(page, "() => document.getElementById('editDescriptionModal').hidden", "החלון נסגר אחרי השמירה")
    assert db.large_files.find_one({"_id": oid})["description"] == "שורה אחת\nשורה שנייה"
    page.reload(wait_until="domcontentloaded")
    assert page.text_content("#fileDescriptionText") == "שורה אחת\nשורה שנייה"


@pytest.mark.parametrize("name, language, prefix", [("demo.py", "python", "file"), ("demo.md", "markdown", "md")])
def test_the_notice_after_a_save_without_the_description(new_page, insert, name, language, prefix):
    """האורך מגיע בכתובת ויורד ממנה, כך שרענון אינו מציג את ההודעה שוב."""
    oid = insert("קודם", file_name=name, programming_language=language)
    page = new_page(f"/{prefix}/{oid}?description_kept=1250&x=1#top")
    text = poll(page, """() => { const n = document.querySelector('[data-description-kept]');
        return { ok: !n.hidden && n.getClientRects().length > 0, text: n.textContent }; }""", "ההודעה מוצגת")["text"]
    assert "1,250" in text and f"{MAX:,}" in text
    assert page.evaluate("() => location.search + location.hash") == "?x=1#top"
    page.reload(wait_until="load")
    assert page.evaluate("() => document.querySelector('[data-description-kept]').hidden") is True


# ---------------------------------------------------------------------------
# התצוגה
# ---------------------------------------------------------------------------

_SHOWN = """() => { const t = document.getElementById('fileDescriptionText'), m = document.getElementById('fileDescriptionMore');
  const r = m.getBoundingClientRect();
  return { lines: Math.round(t.clientHeight / parseFloat(getComputedStyle(t).lineHeight)), cut: t.scrollHeight > t.clientHeight + 1,
           width: t.getBoundingClientRect().width, more: !m.hidden && r.height > 0, label: m.textContent,
           expanded: m.getAttribute('aria-expanded'), target: r.height, moving: t.getAnimations().length }; }"""


def _shown(page, ok: str, what: str):
    return poll(page, f"() => {{ const s = ({_SHOWN})(); return {{ ...s, ok: {ok} }}; }}", what)


@pytest.mark.parametrize("viewport", [TABLET, TABLET_PORTRAIT], ids=["landscape", "portrait"])
def test_on_a_tablet_the_file_page_shows_every_line(new_page, insert, viewport):
    page = new_page(f"/file/{insert(LONG_TEXT)}", viewport)
    page.evaluate("() => document.fonts.ready.then(() => true)")
    shown = page.evaluate(_SHOWN)
    assert shown["lines"] >= LONG_TEXT.count("\n") + 1, "ירידות השורה לא מוצגות"
    assert not shown["cut"] and not shown["more"]
    assert shown["width"] <= 980


def test_on_a_phone_show_more_opens_and_closes(new_page, insert):
    page = new_page(f"/file/{insert(LONG_TEXT)}", PHONE)
    closed = _shown(page, "s.more", "הסימון מוצג")
    assert (closed["lines"], closed["label"], closed["expanded"]) == (2, "הצג עוד", "false")
    assert closed["target"] >= 24

    page.tap("#fileDescriptionMore")
    motion = page.evaluate("""() => { const a = document.getElementById('fileDescriptionText').getAnimations()[0];
        const t = a && a.effect.getTiming(), m = window.AnimUtils.MOTION.fileDescFold;
        return !!t && t.duration === m.duration && t.easing.replace(/ /g, '') === m.easing.replace(/ /g, '').replace(/0?\\./g, '0.'); }""")
    assert motion, "הפתיחה אינה מונפשת בתזמון שב-MOTION"
    opened = _shown(page, "s.expanded === 'true' && s.moving === 0", "נפתח")
    assert opened["lines"] > 8 and not opened["cut"] and opened["label"] == "הצג פחות"

    page.tap("#fileDescriptionMore")
    again = _shown(page, "s.expanded === 'false' && s.moving === 0", "נסגר")
    assert (again["lines"], again["label"]) == (2, "הצג עוד")


def test_on_a_phone_a_short_description_has_no_show_more(new_page, insert):
    page = new_page(f"/file/{insert('תיאור קצר')}", PHONE)
    page.evaluate("() => document.fonts.ready.then(() => true)")
    assert page.evaluate(_SHOWN)["more"] is False


def test_show_more_follows_a_save_and_a_rotation(new_page, insert):
    """אחרי שמירה מהחלון הסימון מופיע בלי רענון; כשהמסך רחב מהסף הוא יורד, וכשחוזרים הוא חוזר."""
    page = new_page(f"/file/{insert()}", PHONE)
    assert page.evaluate(_SHOWN)["more"] is False
    _tap_menu_description(page)
    page.fill("#descModalTextarea", LONG_TEXT[:MAX])
    page.click("#descModalSave")
    _shown(page, "s.more && s.lines === 2", "הסימון הופיע אחרי השמירה")

    page.tap("#fileDescriptionMore")
    page.set_viewport_size({"width": 844, "height": 390})
    _shown(page, "!s.more && !s.cut && s.expanded === 'false'", "במסך רחב אין סימון")
    page.set_viewport_size(PHONE)
    _shown(page, "s.more && s.lines === 2", "הסימון חזר")

    # החלון קורא את התיאור מהפסקה: הסימון לא נכנס אליו.
    _tap_menu_description(page)
    assert page.input_value("#descModalTextarea") == LONG_TEXT[:MAX].strip()


@pytest.mark.parametrize("viewport, lines", [(TABLET_PORTRAIT, None), (PHONE, 3)], ids=["tablet", "phone"])
def test_the_card_in_the_files_page(new_page, insert, viewport, lines):
    insert(LONG_TEXT.replace("\n", " "))
    page = new_page("/files", viewport)
    page.evaluate("() => document.fonts.ready.then(() => true)")
    card = page.evaluate("""() => { const t = document.querySelector('[data-testid="file-card-description"]');
        const r = document.createRange(); r.selectNodeContents(t);
        const end = t.getBoundingClientRect().bottom;
        const tops = (rects) => new Set(rects.map((x) => Math.round(x.top))).size;
        const all = [...r.getClientRects()];
        return { rows: tops(all.filter((x) => x.top < end - 1)), cut: t.scrollHeight > t.clientHeight + 1 }; }""")
    assert card["cut"] is (lines is not None), card
    assert card["rows"] > 3 if lines is None else card["rows"] == lines, card


@pytest.mark.parametrize("viewport", [TABLET, TABLET_PORTRAIT, PHONE], ids=["landscape", "portrait", "phone"])
def test_a_long_word_in_the_description_stays_in_the_card_with_its_buttons(new_page, insert, viewport):
    """כתובת או מזהה ארוכים הרחיבו את העמודה, והכפתורים נחתכו אל מחוץ לכרטיס."""
    insert("x" * 600)
    page = new_page("/files", viewport)
    spot = page.evaluate("""() => { const card = document.querySelector('.file-card'), box = card.getBoundingClientRect();
        const r = document.createRange(); r.selectNodeContents(card.querySelector('[data-testid="file-card-description"]'));
        const rects = [...r.getClientRects(), card.querySelector('.file-card-actions').getBoundingClientRect()];
        return { card: [box.left, box.right], inside: [Math.min(...rects.map((x) => x.left)), Math.max(...rects.map((x) => x.right))] }; }""")
    assert spot["card"][0] <= spot["inside"][0] and spot["inside"][1] <= spot["card"][1], spot
