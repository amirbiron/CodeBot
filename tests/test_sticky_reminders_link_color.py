"""הקישורים והכפתור המשני בחלון התזכורות — בצבע של החלון, בכל ערכה.

החלון (``.notif-popover`` ב-``base.html``) הוא משטח קשיח: הרקע שלו לבן, וכהה ``#2a2a3a`` תחת
``prefers-color-scheme: dark``, ואינו נגזר מהערכה. קבצי הערכות צובעים ``<a>`` ו-``.btn-secondary``
כאלמנט, לרקע של העמוד: ``[data-theme="dark"] a`` וחבריו ב-``dark-mode.css`` ב-``--primary``, ו-
``[data-theme="high-contrast"] a`` ב-``high-contrast.css`` בצהוב, ב-``!important``. נמדד בכרומיום
(14.12.2026, עמוד ``/settings`` אמיתי): לפני השינוי הקישורים בחלון היו ``rgb(255, 255, 0)`` על לבן
בניגודיות גבוהה, ו"דחה לאחר"כ" — ``.btn-secondary`` — היה טקסט לבן על זכוכית לבנה ב-classic.

**הבדיקות טקסטואליות, והיריבים נגזרים מקבצי הערכות** (``_css_rules``), כמו ב-
``tests/test_sticky_notes_link_color.py``: כלל ערכה חדש נכנס לבדיקה מאליו. ``base.html`` טוען את
קבצי הערכות **אחרי** בלוק ה-``<style>`` שלו, ולכן בשוויון ספציפיות הערכה מנצחת — הכללים שלנו חייבים
לגבור ממש. מה שהבדיקה הטקסטואלית אינה רואה — ``@media (prefers-color-scheme: dark)``, והסדר בין כללי הכהה
לבהירים, שבאותה ספציפיות — נבדק בדפדפן: ``test_the_secondary_button_and_the_links_take_the_panels_colours`` ב-
``tests/test_sticky_reminders_polling_browser.py``, עם ה-CSS של ``base.html`` ובלי קבצי הערכות.
"""

from __future__ import annotations

from pathlib import Path

import pytest

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _css_rules import (
    THEME_CSS,
    beats,
    classes_of,
    css_rules,
    state_of,
    subject_of,
    template_css,
    theme_rules_on,
    weight,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
BASE_TEMPLATE = REPO_ROOT / "webapp" / "templates" / "base.html"


def _ours(cls: str) -> list[tuple[str, dict[str, str]]]:
    """הכללים של ``base.html`` שהנושא שלהם נושא את המחלקה ``cls`` — בתוך חלון התזכורות בלבד."""
    return [
        (selector, decls)
        for selector, decls in css_rules(template_css(BASE_TEMPLATE))
        if cls in classes_of(subject_of(selector)) and 'data-kind="reminder"' in selector
    ]


def _offenders(ours, rivals, prop: str) -> list[str]:
    """כל יריב שמצהיר ``prop`` חייב להפסיד לכלל שלנו שחל באותו מצב (``:hover`` של יריב — מול כללים שלנו
    שחלים גם בריחוף: הרגיל ושל ה-``:hover``)."""
    out = []
    for name, selector, decls in rivals:
        rival = weight(selector, decls[prop])
        state = state_of(subject_of(selector))
        candidates = [
            weight(sel, d[prop]) for sel, d in ours if prop in d and state_of(subject_of(sel)) <= state
        ]
        best = max(candidates) if candidates else None
        if best is None or not beats(best, rival):
            out.append(f"{name}: {selector} {rival} מול {best or 'אין כלל שלנו במצב הזה'}")
    return out


@pytest.mark.parametrize("prop", ["color", "opacity", "text-decoration"])
def test_no_theme_rule_on_a_reaches_the_reminder_link(prop):
    """כל כלל ערכה על ``a`` מפסיד לכלל של הקישור בחלון, במצב שבו הוא חל.

    ``opacity`` — כי ``a:hover`` של ``dark-mode.css`` מבהיר בו. ``text-decoration`` — כי הקיצור של ניגודיות
    גבוהה (``!important``) היה מעביר קו גם על התבליט והחץ; הקו יושב על השם בלבד.
    """
    rivals = [(n, s, d) for n, s, d in theme_rules_on("a", {"reminder-link"}) if prop in d]
    assert rivals, f"לא נמצא כלל ערכה על a שמצהיר {prop} — אם הוא הוסר, ההצהרה המקבילה בחלון מיותרת"
    ours = _ours("reminder-link")
    assert ours, "אף כלל ב-base.html אינו מעצב את הקישור בחלון התזכורות"
    offenders = _offenders(ours, rivals, prop)
    assert not offenders, "\n".join(offenders)


def test_the_high_contrast_link_rule_is_important():
    """בלי זה, הבדיקה שלמעלה הייתה עוברת גם על כלל שלנו בלי ``!important`` — מהסיבה הלא נכונה."""
    important = [
        sel for _, sel, decls in theme_rules_on("a", {"reminder-link"})
        if "color" in decls and weight(sel, decls["color"])[0]
    ]
    assert important, "אף כלל ערכה על a אינו !important — אולי ה-!important בחלון כבר מיותר"


def test_the_name_carries_the_underline():
    """הקו התחתון הקבוע על השם — בטאבלט אין ריחוף, והסימון חייב להיראות במצב הרגיל."""
    rules = _ours("reminder-link__name")
    assert any(d.get("text-decoration") == "underline" for _, d in rules), rules


def _theme_rules_on_the_secondary_button():
    """כללי הערכה שהנושא שלהם ``.btn-secondary`` ושחלים על ``<button class="btn btn-secondary">``."""
    out = []
    for path in THEME_CSS:
        for selector, decls in css_rules(path.read_text(encoding="utf-8")):
            subject = subject_of(selector)
            classes = classes_of(subject)
            if "btn-secondary" in classes and classes <= {"btn", "btn-secondary"}:
                out.append((path.name, selector, decls))
    return out


def test_no_ordinary_theme_rule_reaches_the_secondary_button():
    """``color`` של הכפתור המשני: כל כלל ערכה רגיל מפסיד לכלל של החלון.

    ניגודיות גבוהה היא החריג המכוון: ה-``!important`` שלה מנצח, והכפתור שחור עם מסגרת לבנה — נראה על
    שני הרקעים של החלון. הבדיקה מקבעת את זה, כדי ששינוי שם ייראה.
    """
    rivals = [(n, s, d) for n, s, d in _theme_rules_on_the_secondary_button() if "color" in d]
    ordinary = [(n, s, d) for n, s, d in rivals if not weight(s, d["color"])[0]]
    important = [(n, s, d) for n, s, d in rivals if weight(s, d["color"])[0]]
    assert ordinary, "לא נמצא כלל ערכה רגיל על .btn-secondary — אם הוא הוסר, הכלל בחלון מיותר"
    assert [n for n, _, _ in important] == ["high-contrast.css"], important
    ours = _ours("btn-secondary")
    offenders = _offenders(ours, ordinary, "color")
    assert not offenders, "\n".join(offenders)
