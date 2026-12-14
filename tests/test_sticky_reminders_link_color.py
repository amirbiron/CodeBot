"""הקישורים בחלון התזכורות — בצבע של החלון, בכל ערכה.

החלון (``.notif-popover`` ב-``base.html``) הוא משטח של הערכה: הכרטיס שלה (``--card-bg``) על הרקע שלה, והטקסט
``--text-primary``. אבל קבצי הערכות צובעים ``<a>`` כאלמנט, בצבע שנבחר לרקע של העמוד: ``[data-theme="dark"] a``
וחבריו ב-``dark-mode.css`` ב-``--primary``, ו-``[data-theme="high-contrast"] a`` ב-``high-contrast.css`` בצהוב
ובקו תחתון, ב-``!important``. שם פתק בחלון אינו קישור בתוך טקסט אלא שורה שלמה, ולכן הוא בצבע של החלון ובלי קו.

**הבדיקות טקסטואליות, והיריבים נגזרים מקבצי הערכות** (``_css_rules``), כמו ב-
``tests/test_sticky_notes_link_color.py``: כלל ערכה חדש נכנס לבדיקה מאליו. ``base.html`` טוען את
קבצי הערכות **אחרי** בלוק ה-``<style>`` שלו, ולכן בשוויון ספציפיות הערכה מנצחת — הכללים שלנו חייבים
לגבור ממש. את הצבעים כמו שהדפדפן מצייר אותם — הרקע של החלון בכל ערכה, והניגודיות של כל טקסט ושל שני
הכפתורים — מודדת ``test_the_panel_takes_the_theme_colours`` ב-``tests/test_sticky_reminders_polling_browser.py``.
עד דצמבר 2026 החלון היה לבן קבוע, ולכן היו כאן גם כלל לכפתור המשני (שיצא לבן על לבן) וקו תחתון קבוע על השם;
שניהם ירדו עם המשטח הקבוע.
"""

from __future__ import annotations

from pathlib import Path

import pytest

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _css_rules import (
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
    גבוהה (``!important``) היה מעביר קו תחתון על כל השורה; השורה מסמנת לחיצה בצורתה, בלי קו.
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
