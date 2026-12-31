"""בחירה מרובה בעמוד הקבצים — איפה תיבת הסימון יושבת, ומה קורה לכרטיס כשמסמנים אותו.

הדיווח: בטאבלט לרוחב התיבה ישבה על הכפתור השמאלי של הכרטיס והסתירה חלק ממנו. היא הייתה
מוצמדת לפינה, והמקום שלה נוצר מריפוד שנכתב רק לשני טווחי רוחב. עכשיו היא חלק מהפריסה,
ליד הכפתורים (``.file-card-actions`` ב-``multi-select.css``).

כאן נמדדים מלבנים ולחיצות בעמוד ``/files`` האמיתי, דרך ``open_files`` של
``tests/test_files_bulk_exit_browser.py``. מדולג כשאין Chromium.
"""

from __future__ import annotations

import pytest
from bson import ObjectId

pytest.importorskip("playwright", reason="playwright אינו מותקן")

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import poll  # noqa: E402
from test_files_bulk_exit_browser import NOW, USER_ID, browser, open_files  # noqa: E402,F401


def _file(n: int, name: str, language: str) -> dict:
    return {"_id": ObjectId(f"0123456789abcdef0123ac{n:02d}"), "user_id": USER_ID, "file_name": name,
            "programming_language": language, "file_size": 10, "lines_count": 1, "created_at": NOW, "updated_at": NOW}


#: ל-Markdown יש כפתור נוסף (🌐), והוא השמאלי. השם הארוך יורד לשתי שורות.
FILES = [_file(1, "a.py", "python"), _file(2, "notes.md", "markdown"),
         _file(3, "a_long_file_name_that_takes_more_than_one_line_in_a_card.md", "markdown")]
MD_CARD = 1

#: במקום הגיליון של Font Awesome: אייקון ברוחב של ``fa-eye``, ושם הגופן שלפיו ``base.html`` מזהה שהאייקונים נטענו.
ICONS_CSS = """.fas,.far,.fab{font-family:"Font Awesome 6 Free";font-style:normal;line-height:1;display:inline-block}
.fas::before,.far::before,.fab::before{content:"\\f06e";display:inline-block;width:1.125em}"""

#: אוסף את התנועות של ``scale`` שהופעלו דרך ``Element.animate``.
RECORD_SCALE_JS = """window.__scaled = [];
const animate = Element.prototype.animate;
Element.prototype.animate = function (frames, timing) {
  if (JSON.stringify(frames).includes('scale') && this.classList.contains('file-card')) {
    window.__scaled.push({id: this.dataset.fileId, duration: timing.duration, easing: timing.easing});
  }
  return animate.call(this, frames, timing);
};"""

LAYOUT_JS = """() => [...document.querySelectorAll('.file-card')].map((card) => {
  const rect = (el) => { const r = el.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom}; };
  const box = card.querySelector('.file-checkbox');
  return {card: rect(card), box: box && rect(box), buttons: [...card.querySelectorAll('.btn')].map(rect),
          view: !!card.querySelector('a[href^="/md/"]'), download: !!card.querySelector('[data-testid="file-card-download"]')};
})"""


def _settle(page):
    """מחכה לסוף התנועות: הכניסה של הכרטיסים, והשקיעה."""
    poll(page, "() => [...document.querySelectorAll('.file-card')].every((c) => c.getAnimations().every((a) => a.playState !== 'running'))",
         "התנועות של הכרטיסים נגמרו")


def _start(page):
    _settle(page)
    page.click("#multiSelectToggleBtn")
    poll(page, "() => document.body.classList.contains('multi-select-active')", "מצב הבחירה נדלק")


def _card(page, index: int) -> dict:
    return page.evaluate("""(i) => {
      const c = document.querySelectorAll('.file-card')[i], r = c.getBoundingClientRect();
      return {left: r.left, right: r.right, opacity: getComputedStyle(c).opacity, selected: c.classList.contains('selected')};
    }""", index)


def _box_center(page, index: int) -> tuple[float, float]:
    """מרכז התיבה, באמצע המסך: סרגל הפעולות שעולה אחרי הסימון מכסה את התחתית."""
    box = page.locator(".file-checkbox").nth(index)
    box.evaluate("(el) => el.scrollIntoView({block: 'center', behavior: 'instant'})")
    r = box.bounding_box()
    return r["x"] + r["width"] / 2, r["y"] + r["height"] / 2


@pytest.mark.parametrize("compact", [False, True], ids=["full", "compact"])
@pytest.mark.parametrize("icons", [True, False], ids=["icons", "labels"])
@pytest.mark.parametrize("width", [1280, 900, 390])
def test_the_box_has_its_own_place_left_of_the_buttons(browser, monkeypatch, width, icons, compact):  # noqa: F811
    ctx, page, errors = open_files(browser, monkeypatch, files=FILES, width=width, compact=compact,
                                   icons_css=ICONS_CSS if icons else None)
    try:
        assert page.evaluate("document.body.classList.contains('no-fa-icons')") is (not icons)
        _start(page)
        cards = page.evaluate(LAYOUT_JS)
        assert [c["view"] for c in cards] == [False, True, True]
        assert [c["download"] for c in cards] == [not compact] * 3
        for c in cards:
            card, box, buttons = c["card"], c["box"], c["buttons"]
            assert box["r"] - box["l"] > 15, f"התיבה לא מצוירת: {box}"
            assert box["r"] <= min(b["l"] for b in buttons), f"התיבה לא משמאל לכל הכפתורים: {c}"
            first_row = min(b["t"] for b in buttons), min(b["b"] for b in buttons)
            assert first_row[0] <= box["t"] and box["b"] <= first_row[1], f"התיבה לא בשורה הראשונה של הכפתורים: {c}"
            for r in [box, *buttons]:
                assert card["l"] <= r["l"] and r["r"] <= card["r"] and card["t"] <= r["t"] and r["b"] <= card["b"], \
                    f"יוצא מהכרטיס, שחותך אותו: {r} מול {card}"
            assert box["l"] - card["l"] < 20, f"התיבה לא בקצה השמאלי של הכרטיס: {c}"
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("width", [1280, 900, 390])
def test_outside_the_mode_the_box_takes_no_place_and_no_focus(browser, monkeypatch, width):  # noqa: F811
    ctx, page, errors = open_files(browser, monkeypatch, files=FILES, width=width, icons_css=ICONS_CSS)
    try:
        _settle(page)
        with_box = page.evaluate(LAYOUT_JS)
        assert page.evaluate("() => { const b = document.querySelector('.file-checkbox'); b.focus(); return document.activeElement === b; }") is False
        page.evaluate("document.querySelectorAll('.file-selection').forEach((el) => el.remove())")
        without = page.evaluate(LAYOUT_JS)
        assert len(with_box) == 3
        for a, b in zip(with_box, without):
            assert (a["card"], a["buttons"]) == (b["card"], b["buttons"])
        assert errors == []
    finally:
        ctx.close()


def test_only_the_box_selects_and_it_is_named_after_the_file(browser, monkeypatch):  # noqa: F811
    ctx, page, errors = open_files(browser, monkeypatch, files=FILES, icons_css=ICONS_CSS)
    try:
        _start(page)
        page.locator(".file-card").nth(MD_CARD).locator(".file-name-text").click()
        assert page.evaluate("window.multiSelect.getSelectedCount()") == 0
        page.get_by_role("checkbox", name="notes.md").click()
        assert page.evaluate("window.multiSelect.getSelectedFiles().map((f) => f.name)") == ["notes.md"]
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("width", [1280, 390])
@pytest.mark.parametrize("theme", ["classic", "dark"])
def test_a_selected_card_sinks_and_the_same_point_brings_it_back(browser, monkeypatch, theme, width):  # noqa: F811
    """הכרטיס קטן ב-8 פיקסלים מכל צד, ונשאר גלוי אחרי שאנימציית הכניסה — שמחזיקה את ``opacity`` ואת ``transform`` —
    נגמרה. והתיבה זזה פחות מחצי הרוחב שלה, ולכן לחיצה שנייה באותה נקודה עוד פוגעת בה."""
    ctx, page, errors = open_files(browser, monkeypatch, files=FILES, theme=theme, width=width, icons_css=ICONS_CSS,
                                   init=RECORD_SCALE_JS)
    try:
        assert page.evaluate("document.documentElement.dataset.theme") == theme
        _start(page)
        x, y = _box_center(page, MD_CARD)
        before = _card(page, MD_CARD)

        page.mouse.click(x, y)
        _settle(page)
        sunk = _card(page, MD_CARD)
        assert (sunk["selected"], sunk["opacity"]) == (True, "1")
        assert sunk["left"] - before["left"] == pytest.approx(8, abs=0.2)
        assert before["right"] - sunk["right"] == pytest.approx(8, abs=0.2)

        page.mouse.click(x, y)
        _settle(page)
        assert _card(page, MD_CARD) == before

        motion = page.evaluate("({duration, easing} = window.AnimUtils.MOTION.filePick)")
        assert page.evaluate("window.__scaled") == [{"id": str(FILES[MD_CARD]["_id"]), **motion}] * 2
        assert errors == []
    finally:
        ctx.close()


def test_clearing_the_selection_moves_the_cards_back(browser, monkeypatch):  # noqa: F811
    """``clearSelection`` לא עובר דרך ``handleFileSelection``."""
    ctx, page, errors = open_files(browser, monkeypatch, files=FILES, icons_css=ICONS_CSS, init=RECORD_SCALE_JS)
    try:
        _start(page)
        page.click("#selectAllBtn")
        _settle(page)
        page.evaluate("window.__scaled = []")
        page.keyboard.press("Escape")
        assert page.evaluate("window.__scaled.map((s) => s.id)") == [str(f["_id"]) for f in FILES]
        assert page.evaluate("document.querySelectorAll('.file-card.selected').length") == 0
        assert errors == []
    finally:
        ctx.close()


def test_a_restored_selection_appears_sunk_without_moving(browser, monkeypatch):  # noqa: F811
    ctx, page, errors = open_files(browser, monkeypatch, files=FILES, icons_css=ICONS_CSS, init=RECORD_SCALE_JS)
    try:
        _start(page)
        before = _card(page, MD_CARD)
        page.locator(".file-checkbox").nth(MD_CARD).click()
        assert len(page.evaluate("window.__scaled")) == 1, "בקרה: סימון רגיל כן זז"
        page.reload()
        poll(page, "() => window.multiSelect?.getSelectedCount() === 1", "הבחירה שוחזרה")
        _settle(page)
        after = _card(page, MD_CARD)
        assert (after["selected"], after["opacity"]) == (True, "1")
        assert after["left"] - before["left"] == pytest.approx(8, abs=0.2)
        assert page.evaluate("window.__scaled") == []
        assert errors == []
    finally:
        ctx.close()


def test_with_reduced_motion_the_card_is_sunk_at_once(browser, monkeypatch):  # noqa: F811
    ctx, page, errors = open_files(browser, monkeypatch, files=FILES, icons_css=ICONS_CSS, init=RECORD_SCALE_JS, reduced=True)
    try:
        _start(page)
        before = _card(page, MD_CARD)
        left = page.evaluate("""(i) => {
          const card = document.querySelectorAll('.file-card')[i];
          card.querySelector('.file-checkbox').click();
          return card.getBoundingClientRect().left;
        }""", MD_CARD)
        assert left - before["left"] == pytest.approx(8, abs=0.2)
        assert page.evaluate("window.__scaled") == []
        assert errors == []
    finally:
        ctx.close()
