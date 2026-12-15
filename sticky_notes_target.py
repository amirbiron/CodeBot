"""
Sticky Notes Target — לאיזה משטח הפתק שייך, ומי אוכף שהוא שייך לאחד בדיוק.

פתק דביק שייך ל**יעד אחד בדיוק** — קובץ, לוח, קובץ בריפו ממורר
(``repo_name`` + ``repo_path`` יחד), או הארכיון (``archived_at``). לעולם
לא לשניים ולעולם לא לאף אחד.
המודול הזה הוא המקום היחיד שיודע את הכלל הזה, והוא טהור בכוונה: בלי Flask,
בלי pymongo, בלי ``get_db``. כך גם ``webapp``, גם ``mcp_server`` וגם
``services`` יכולים לייבא אותו — בדיוק כמו ``sticky_notes_scope`` שכבר מיובא
משלושה מודולים.

למה מודול ולא בדיקה בראוט: שישה מודולים כותבים היום ישירות ל-``sticky_notes``
(``webapp/sticky_notes_api``, ``mcp_server/backend``, ``sticky_notes_scope``,
``services/personal_backup_service``, ``webapp/app``, ``webapp/push_api``).
"אילוץ בשכבת הוולידציה" הוא הצהרה ריקה כל עוד השכבה לא קיימת, ולכן
:func:`build_note_target` מקבלת **כוונה** ומחזירה את שדות היעד — ומריצה
ולידציה לפני ההחזרה. מי שקורא לה אינו יכול לייצר מסמך לא חוקי.

בעדכון אין צורך באכיפה נוספת: ``update_note`` ו-``batch`` בונים את השדות
מ-allowlist מפורש, ו-``file_id``/``board_id`` פשוט אינם ברשימה. זו הצורה
החזקה של האילוץ — לא בדיקה שאפשר לשכוח, אלא שדה שלא קיים בקלט.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Tuple

from file_dates import stored_instant


#: ``IndexNotFound`` — מונגו מחזיר אותו כשמפילים אינדקס שכבר אינו שם.
_INDEX_NOT_FOUND = 27


class NoteTargetError(ValueError):
    """יעד הפתק אינו חוקי — שני משטחים, או אף אחד."""


class NoteTitleTypeError(ValueError):
    """שם שנשלח לעדכון של פתק ואינו מחרוזת — :func:`title_update_fields`.

    **הזהות בסוג ולא בטקסט**, כמו :class:`NoteQuotaError`: מי שתופס מחזיר ללקוח את הקוד ``invalid_title``
    כליטרל, ולא ``str(exc)``.
    """


class NoteQuotaError(ValueError):
    """חריגה מתקרת הפתקים, או ספירה שלא הצליחה.

    שני המקרים מיוצגים כתת-מחלקות, ו**זהות השגיאה חיה בסוג ולא בטקסט**.
    ``except NoteQuotaError`` ממשיך לתפוס את שניהם, אבל מי שצריך להחזיר קוד
    ללקוח תופס את התת-מחלקה ומחזיר ליטרל — ולא ``str(exc)``.

    הסיבה: ``str`` על חריגה הוא הבטחה שאיש לא אוכף. ``raise`` אחד עתידי
    שמשרשר נתיב או שאילתה מוצא אותם ללקוח, ו-CodeQL מסמן בדיוק את הזרימה
    הזו. סוג של חריגה לא נושא טקסט שאפשר לדלוף.
    """


class NoteQuotaUnknown(NoteQuotaError):
    """הספירה נכשלה, ולכן אי אפשר לדעת אם יש מקום."""


class NoteQuotaExceeded(NoteQuotaError):
    """התקרה מלאה."""


#: מצבי המיקום של פתק. ``surface`` = מעוגן למשטח שמתחתיו (הלוח), ``screen`` =
#: צמוד לחלון גם כשהמשטח זז. ``anchored`` שמור לפתקי קבצים, שבהם המיקום נגזר
#: משורת מקור — היום הם עדיין מקודדים את המצב בתוך ``anchor_id`` בעזרת
#: sentinels, ולכן הערך הזה אינו בשימוש עדיין. הוא ברשימה כדי שכשהם יעברו
#: לשדה אמיתי לא יידרש שינוי שם.
NOTE_MODES = ("surface", "screen", "anchored")

#: מה שפתק **לוח** רשאי להיות. ``anchored`` דורש שורות מקור, ובלוח אין
#: כאלה — ערך כזה שיגיע מה-API היה מייצר פתק שמחשב את מיקומו מול עוגן
#: שאינו קיים.
BOARD_NOTE_MODES = ("surface", "screen")
DEFAULT_BOARD_MODE = "surface"

#: תקרת אורך התוכן של פתק, בתווים.
#:
#: **מקור האמת היחיד.** המספר הזה היה מוקלד ידנית ב-15 מקומות — 12 פעמים
#: ב-``webapp/sticky_notes_api.py``, פעם ב-``mcp_server/handlers.py``, פעם
#: ב-JS ופעמיים בתיעוד. משמעות הפיזור הזו היא שכל שינוי ערך משאיר מאחור
#: מסלול אחד שאוכף מספר אחר, ומי שנתקל בו רואה חיתוך בלי הסבר.
#:
#: **תקרת ההעברה של הוובאפ נגזרת ממנו, ולכן היא אינה קיר.** ``content_b64`` נבדק
#: מול ``MAX_CONTENT_B64_CHARS`` ב-``webapp/sticky_notes_api.py``, שמחושב מהמספר
#: הזה, ולא מול מספר מוקלד משלו.
#:
#: **הקיר הבא הוא תקרת התשובה של ה-MCP** (``OUTPUT_BYTE_BUDGET``): פתק אחד חוזר
#: שלם בתשובה אחת של ``codekeeper_get_note`` ושל ``codekeeper_show_note``. המקרה
#: הגרוע — כל שדה בתקרה שלו, בתו שהכי יקר כ-JSON — נמדד ב-
#: ``test_the_largest_possible_note_fits_the_declared_ceiling_whole``
#: (``tests/test_mcp_note_view.py``), ומי שמעלה את המספר הזה מריץ אותו.
#:
#: עד נובמבר 2026 התקרה הייתה 20,000. היא נקבעה אז לפי תקרת ההעברה, שהייתה
#: מוקלדת בנפרד (``max_b64_len=120000``), ולכן כל הגדלה דרשה לשנות שני מספרים.
MAX_NOTE_CHARS = 30_000

#: תקרת פתקים ללוח יחיד.
MAX_NOTES_PER_BOARD = 200

#: תקרת פתקים לקובץ ריפו יחיד.
#:
#: אותה מוסכמה כמו :data:`MAX_NOTES_PER_BOARD`, אבל נמוכה בכוונה: פתק על
#: קובץ הוא הערה, לא מסמך. עשרים פתקים על קובץ אחד הם סימן שהתוכן שייך
#: לעמוד תיעוד. **בניגוד לתקרת המשתמש, זו נאכפת גם על אדמין** — דפדפן
#: הריפו חסום לאדמינים, אז אם היא הייתה פטורה-לאדמין (כמו
#: :data:`MAX_NOTES_PER_USER`) היא לא הייתה נאכפת על אף אחד. מטרתה שמירת
#: צורת-תוכן, לא הגנת-משאבים, ולכן הקורא מעביר לה ``is_admin=False`` תמיד.
MAX_NOTES_PER_REPO_FILE = 20

#: תקרת פתקים לכל המשתמש, על פני קבצים ולוחות כאחד.
#:
#: שתיהן כאן ולא ב-``webapp`` מאותה סיבה שהביאה את :data:`MAX_NOTE_CHARS`
#: הנה: ``mcp_server`` אינו יכול לייבא מהוובאפ (מודול Flask כבד), ולכן כל
#: תקרה שיושבת שם נאלצת להיות מוקלדת שוב בצד השני. שני מספרים שמסונכרנים
#: בתקווה הם מספר אחד שגוי שמחכה.
MAX_NOTES_PER_USER = 1000

#: תקרת פתקי הארכיון למשתמש — **בנוסף** ל-:data:`MAX_NOTES_PER_USER`, ולא בתוכה.
#:
#: פתק בארכיון אינו נספר בתקרת המשתמש (:func:`active_notes_filter`), ולכן העברה
#: לארכיון מפנה מקום. התקרה הזו עומדת לבדה, כי בלעדיה הארכיון היה הדרך לעקוף
#: את התקרה הראשונה בלי גבול. היא הגנת-משאבים ולא צורת-תוכן, ולכן אדמין פטור
#: ממנה כמו מתקרת המשתמש (ראו :func:`check_note_quota`).
MAX_ARCHIVED_NOTES_PER_USER = 500

#: אורך מרבי לשם פתק. שם הוא תווית קצרה בשורת הכפתורים, לא כותרת.
MAX_NOTE_TITLE = 80

#: כמה **תווים** מגוף הפתק מוצגים בתוצאת חיפוש.
#:
#: תווים, לא בייטים: החיתוך נעשה ב-``$substrCP`` והמדידה ב-``$strLenCP``,
#: כי :data:`MAX_NOTE_CHARS` הוא תקרה בתווים והתוכן עברי. ``$substrBytes``
#: על אותו מספר נוחת באמצע אות ומפיל את השאילתה — זה האירוע שתועד
#: ב-``amir-bug-patterns`` H6.
#:
#: כאן ולא בוובאפ כי גם השרת חותך וגם העמוד מספר "יש עוד", ושני מספרים
#: שמסונכרנים בתקווה הם מספר אחד שגוי שמחכה.
NOTE_SEARCH_PREVIEW_CHARS = 200

#: הגבולות של מיקום וגודל של פתק, בפיקסלים — ``(ברירת מחדל, מינימום, מקסימום)``. **מקור האמת היחיד.**
#:
#: עד דצמבר 2026 ארבעת הזוגות האלה היו מוקלדים חמש פעמים ב-``webapp/sticky_notes_api.py`` (יצירת פתק
#: קובץ, לוח וריפו, העדכון וה-batch), והשחזור מגיבוי (``services/personal_backup_service``) כתב את
#: הערכים מקובץ ה-ZIP בלי בדיקה בכלל. ערך שאינו מספר שנשמר במסד מפיל את ``_as_note_response`` (שעושה
#: ``int`` על השדה) — כלומר את טעינת כל הפתקים של הקובץ או הלוח, ולא רק של הפתק הפגום.
NOTE_POSITION_X_BOUNDS: Tuple[int, int, int] = (100, 0, 100_000)
NOTE_POSITION_Y_BOUNDS: Tuple[int, int, int] = (100, 0, 1_000_000)
NOTE_WIDTH_BOUNDS: Tuple[int, int, int] = (250, 120, 1200)
NOTE_HEIGHT_BOUNDS: Tuple[int, int, int] = (200, 80, 1200)


def coerce_bounded_int(value: Any, default: int, min_v: Optional[int] = None, max_v: Optional[int] = None) -> int:
    """``int(value)`` בתוך ``[min_v, max_v]``; ערך ש-``int`` אינו מקבל — ``default``, גם הוא בתוך הגבולות.

    הועבר לכאן מ-``webapp/sticky_notes_api._coerce_int`` כמו שהוא (דצמבר 2026), כדי ששחזור הגיבוי —
    שאינו מייבא את הוובאפ — יבדוק מיקום וגודל באותו כלל בדיוק. הקוראים: :func:`note_position_fields` ו-
    :func:`note_size_fields`.
    """
    try:
        x = int(value)
    except Exception:
        # ``TypeError`` ל-``None`` ולמילון, ``ValueError`` למחרוזת ול-NaN, ``OverflowError`` לאינסוף —
        # כולם "אין מספר", וברירת המחדל היא ההתנהגות המוצהרת שלהם.
        x = int(default)
    if min_v is not None and x < min_v:
        x = min_v
    if max_v is not None and x > max_v:
        x = max_v
    return x


def note_position_fields(x: Any, y: Any) -> Dict[str, int]:
    """``position_x`` / ``position_y`` לשמירה, בגבולות :data:`NOTE_POSITION_X_BOUNDS` / :data:`NOTE_POSITION_Y_BOUNDS`."""
    return {
        "position_x": coerce_bounded_int(x, *NOTE_POSITION_X_BOUNDS),
        "position_y": coerce_bounded_int(y, *NOTE_POSITION_Y_BOUNDS),
    }


def note_size_fields(width: Any, height: Any) -> Dict[str, int]:
    """``width`` / ``height`` לשמירה, בגבולות :data:`NOTE_WIDTH_BOUNDS` / :data:`NOTE_HEIGHT_BOUNDS`."""
    return {
        "width": coerce_bounded_int(width, *NOTE_WIDTH_BOUNDS),
        "height": coerce_bounded_int(height, *NOTE_HEIGHT_BOUNDS),
    }


#: אורך מרבי של עוגן של פתק קובץ (``anchor_id`` / ``anchor_text``), בתווים.
NOTE_ANCHOR_MAX_CHARS = 256


def normalize_note_anchor(value: Any) -> Optional[str]:
    """עוגן של פתק קובץ לשמירה — עד :data:`NOTE_ANCHOR_MAX_CHARS` תווים, או ``None`` כשאין.

    **מקום אחד שמחליט**, לשלושת מסלולי הכתיבה בוובאפ (יצירה, עדכון, batch) ולשחזור מגיבוי. עד דצמבר 2026
    הכלל היה מוקלד שלוש פעמים כ-``(value or '').strip()[:256]``, וערך שאינו מחרוזת הפיל את הבקשה ב-500.
    **קיצוץ ולא סירוב:** העוגן הוא תווית שהלקוח מחשב מהכותרת שהפתק נצמד אליה, לא טקסט שהמשתמש הקליד —
    אותו נימוק של ``note_threads.MAX_CLIENT_NAME_CHARS``.
    """
    if not isinstance(value, str):
        return None
    return value.strip()[:NOTE_ANCHOR_MAX_CHARS] or None


def normalize_note_line(value: Any) -> Optional[int]:
    """שורת מקור של פתק קובץ (``line_start`` / ``line_end``) ביצירה: מספר שלם כמו שהוא, וכל השאר ``None``."""
    return int(value) if isinstance(value, int) else None


def normalize_note_title(value: Any) -> str:
    """שם פתק מנורמל, או מחרוזת ריקה.

    **מחרוזת ריקה משמעותה "אין שם", והשדה נמחק מהמסמך** ולא נשמר כ-``""``.
    זה לא קוסמטי: האינדקס הייחודי משתמש ב-``partialFilterExpression`` עם
    ``$exists``, ולכן שני פתקים עם ``title: ""`` היו מתנגשים זה בזה. פתק
    בלי השדה כלל פשוט אינו באינדקס.

    (``$ne`` אינו נתמך ב-``partialFilterExpression`` — נבדק מול מונגו
    7.0 ונדחה ב-``Error in specification``. ``$exists`` נתמך.)

    **רק מחרוזת היא שם.** ``str(value)`` על גוף JSON שרירותי הופך
    ``["a", "b"]`` ל-``"['a', 'b']"`` ו-``{"x": 1}`` ל-``"{'x': 1}"`` —
    כלומר ייצוג פייתון פנימי נשמר במסד ומוצג למשתמש כשם הפתק. כל טיפוס
    שאינו ``str`` נחשב "אין שם", בדיוק כמו מחרוזת ריקה.
    """
    return canonical_title_text(value)[:MAX_NOTE_TITLE]


def title_update_fields(value: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """שם שנשלח לעדכון של פתק קיים — ``(set_fields, unset_fields)``, לפני :func:`drop_unchanged_edits`.

    ``({"title": שם}, {})`` כשאחרי :func:`normalize_note_title` נשאר שם, ו-``({}, {"title": ""})`` כשלא —
    **מחרוזת ריקה, או רווחים בלבד, מוחקת את השם** ולא נשמרת כ-``""`` (ההסבר ב-:func:`normalize_note_title`).

    **ערך שאינו מחרוזת — ``null``, מספר, מילון, רשימה — זורק** :class:`NoteTitleTypeError`, והכותב עונה
    ``invalid_title`` לפני כל כתיבה. ``normalize_note_title`` הופכת אותו ל"אין שם", וביצירה זה רק פתק בלי
    שם; בעדכון זה היה **מוחק** את השם השמור, על בקשה שלא ביקשה את זה. הבדיקה כאן ולא בכל כותב, כי שם
    הגבול נשמר לכל הדלתות: לוובאפ אין ולידציה של טיפוס לפני הראוט, וה-pydantic של כלי ה-MCP פוטר רק את
    הדלת שהצהירה עליו (``amir-bug-patterns``, ``external-input-isinstance``, ה-False positives). הלקוח
    של הוובאפ שולח תמיד מחרוזת (``titleInput.value`` ב-``sticky-notes.js``), ומחיקה נשלחת כ-``""``.

    **מקום אחד שמחליט**, לשלושת הכותבים של שם בפתק קיים — ``update_note`` ו-``batch_update_notes``
    ב-``webapp/sticky_notes_api.py`` ו-``ProductionBackend.update_note`` ב-MCP. עד דצמבר 2026 ההמרה
    הייתה מוקלדת בכל אחד מהם בנפרד, ושם שאינו מחרוזת מחק את השם בוובאפ.
    """
    if not isinstance(value, str):
        raise NoteTitleTypeError(type(value).__name__)
    title = normalize_note_title(value)
    if title:
        return {"title": title}, {}
    return {}, {"title": ""}


def canonical_title_text(value: Any) -> str:
    """אותה קנוניזציה של שם פתק — **בלי הקיצוץ**.

    הפיצול אינו סגנוני. ל-:func:`normalize_note_title` שתי עבודות נפרדות:
    קנוניזציה (טיפוס, ``strip``, כיווץ לשורה אחת) וקיצוץ לתקרה. מי שרוצה
    לדעת אם הקלט **חרג** מהתקרה אינו יכול לשאול את הפלט שלה — הוא כבר
    קוצץ, ולכן ``len(...) > MAX_NOTE_TITLE`` שם הוא תמיד ``False``.

    זה נצרך בחיפוש: שאילתה ארוכה מכל שם אפשרי לעולם לא תתפוס דבר, וקיצוץ
    שקט שלה מחזיר תוצאות עבור **קידומת** — כלומר תשובה לשאלה אחרת מזו
    שנשאלה, בלי שום סימן. הקנוניזציה עצמה נשארת מוגדרת פעם אחת, כאן.
    """
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text:
        return ""
    # שורה אחת: שם שנשפך לשתי שורות שובר את שורת הכפתורים
    return " ".join(text.split())


#: תקרת התווים של מה ש-:func:`note_label` מציגה — **התקרה של שם**, :data:`MAX_NOTE_TITLE`:
#: מה שעומד במקום השם מקבל את הגבול שלו. בלי תקרה, שורה ראשונה ארוכה — שורה אחת יכולה
#: להחזיק את כל :data:`MAX_NOTE_CHARS` — הייתה מגיעה שלמה לגוף התראת הפוש, שבו שירות
#: הפוש רשאי לדחות כל מה שמעבר ל-4096 בתים (RFC 8030 §7.2), לחלונית הפעמון ולדשבורד.
#: החיתוך בתווים ולא בבתים (H6).
NOTE_LABEL_MAX_CHARS = MAX_NOTE_TITLE

#: השדות ש-:func:`note_label` קוראת — היטלה למי ששולף פתק רק בשבילה.
NOTE_LABEL_FIELDS: Dict[str, int] = {"title": 1, "content": 1, "anchor_text": 1}


def note_label(note: Mapping[str, Any]) -> str:
    """השם שבו פתק מוצג בשורה אחת קצרה — בהתראת הפוש של תזכורת, בחלונית הפעמון ובדשבורד.

    **שם הפתק, אם יש לו** (אותה קנוניזציה של השמירה, ולכן ערך שאינו מחרוזת נחשב
    "אין שם"). בלי שם — **השורה הראשונה של התוכן** (הראשונה שיש בה טקסט), ובלי תוכן
    (פתק שנוצר ונשאר ריק) — טקסט העוגן, הכותרת בקובץ שהפתק נצמד אליה. בלי כל אלה —
    מחרוזת ריקה, והצרכן מחליט מה להציג.

    **מקום אחד שמחליט.** עד נובמבר 2026 היו שלושה עותקים: ``push_api._coerce_preview``
    ו-``reminders_list`` לקחו שש מילים מתחילת התוכן, ו-``app._extract_note_preview``
    בדשבורד לקח את השורה הראשונה. שלושתם נכתבו לפני שלפתקים היו שמות, ולכן אף אחד מהם
    לא הכיר אותם.

    מה שארוך מ-:data:`NOTE_LABEL_MAX_CHARS` תווים נחתך שם, ומקבל "…" — **גם שם.** השם
    נקרא ב-:func:`canonical_title_text`, בלי הקיצוץ של :func:`normalize_note_title`:
    קיצוץ שקט היה מציג שם חתוך בלי שום סימן.
    """
    title = canonical_title_text(note.get("title"))
    if title:
        label = title
    else:
        # טקסט העוגן רק כשהתוכן ריק — כמו בעותקים שהפונקציה החליפה (``content or
        # anchor_text``). תוכן של רווחים בלבד אינו ריק, ולכן גם כאן הוא לא נופל לעוגן.
        content = note.get("content")
        source = content if isinstance(content, str) and content else note.get("anchor_text")
        text = source.strip() if isinstance(source, str) else ""
        if not text:
            return ""
        # שורה אחת, ורווחים מכווצים — כמו בשם (``canonical_title_text``).
        label = " ".join(text.splitlines()[0].split())
    if len(label) > NOTE_LABEL_MAX_CHARS:
        return label[:NOTE_LABEL_MAX_CHARS].rstrip() + "…"
    return label


#: מפרט האינדקס שאוכף "שם אחד לכל לוח" — **מקור האמת היחיד**.
#:
#: הוא כאן ולא ב-``webapp`` מאותה סיבה שהביאה הנה את התקרות: גם ה-webapp
#: וגם ``mcp_server`` כותבים פתקים עם שם, ושניהם מחזירים ``duplicate_title``
#: כשהמסד דוחה. אכיפה שקיימת רק בצד אחד היא הבטחה שהצד השני מפר בשקט.
#:
#: **למה גם ``board_id`` בפילטר:** בלעדיו פתקי **קבצים** נכנסים לאינדקס עם
#: ``board_id`` חסר, כלומר כולם חולקים את אותו ערך מפתח — ושני פתקים על
#: שני קבצים שונים עם אותו שם נדחים ב-E11000. נמדד מול מונגו 7.0.14:
#: עם הפילטר הישן ההוספה השנייה נדחתה, עם החדש היא עוברת, והייחודיות בתוך
#: לוח נשמרת. זו גם ההתנהגות שביקשנו — בקבצים אותו שם הוא גרסה נוספת, לא
#: התנגשות.
#: **למה השם נושא גרסה:** מונגו אינו יודע לשנות שם של אינדקס, ואינדקס
#: קיים עם אפשרויות שונות נדחה ב-``code 86``. כלומר עדכון "במקום" מחייב
#: להפיל ואז לבנות — וברגעים שבין השניים אין ייחודיות כלל, ושתי בקשות
#: מקבילות יכולות להכניס שני שמות זהים לאותו לוח. אז הבנייה החדשה נכשלת,
#: והאכיפה נשארת מושבתת.
#:
#: עם שם ממוספר הסדר מתהפך: **בונים את החדש, ורק אז מפילים את הישן.**
#: בכל רגע נתון יש לפחות אינדקס ייחודי אחד. נמדד מול מונגו 7.0.14 — שני
#: אינדקסים על אותם מפתחות עם ``partialFilterExpression`` שונה **מותרים**
#: לחיות זה לצד זה, ובכל אחד מארבעת הצעדים הייחודיות נאכפה.
#:
#: שינוי עתידי במפרט ← להעלות ל-``_v3`` ולהוסיף את ``_v2`` לרשימה שמתחת.
ONE_TITLE_PER_BOARD_INDEX: Dict[str, Any] = {
    "keys": [("user_id", 1), ("board_id", 1), ("title", 1)],
    "name": "one_title_per_board_v2",
    "unique": True,
    "partialFilterExpression": {"title": {"$exists": True}, "board_id": {"$exists": True}},
}

#: שמות של גרסאות קודמות. מופלים **רק אחרי** שהאינדקס הנוכחי אומת במסד.
SUPERSEDED_TITLE_INDEX_NAMES: Tuple[str, ...] = ("one_title_per_board",)


#: אינדקס מקביל לפתקי ריפו — "שם אחד לכל קובץ בריפו".
#:
#: פתק ריפו אין לו ``board_id``, ולכן הוא נופל **מחוץ** ל-
#: :data:`ONE_TITLE_PER_BOARD_INDEX` (שהפילטר שלו דורש ``board_id`` קיים) —
#: כלומר בלי אינדקס משלו הוא מקבל אפס ייחודיות שם, בשקט. הפילטר כאן דורש
#: ``repo_path`` קיים, בדיוק כמו שהאח שלו דורש ``board_id``, ומאותה סיבה:
#: פתקי קובץ/לוח (בלי ``repo_path``) נופלים מחוץ לאינדקס ואינם מתנגשים בו.
#:
#: הנורמליזציה של :func:`normalize_repo_path` חלה **גם על המפתח הזה** — היא
#: רצה בכתיבה, ולכן ``docs/x.rst`` ו-``/docs/x.rst`` נשמרים כאותו ערך
#: ומתנגשים כראוי, במקום להיות שני מפתחות שונים שהייחודיות מחמיצה ביניהם.
#:
#: שינוי עתידי במפרט ← להעלות ל-``_v2`` ולהוסיף את ``_v1`` לרשימה שמתחת.
ONE_TITLE_PER_REPO_FILE_INDEX: Dict[str, Any] = {
    "keys": [("user_id", 1), ("repo_name", 1), ("repo_path", 1), ("title", 1)],
    "name": "one_title_per_repo_file_v1",
    "unique": True,
    # **שני חצאי היעד נדרשים בפילטר**, לא רק ``repo_path``. מסמך פגום
    # שנושא ``repo_path`` בלי ``repo_name`` (מסלול כתיבה עוקף, או נתון ישן)
    # אינו יעד ריפו חוקי; בלי ``repo_name`` בפילטר הוא בכל זאת נכנס
    # לאינדקס תחת ``repo_name`` חסר, ושניים כאלה עם אותו שם היו מתנגשים
    # — או מפילים את בניית האינדקס. הדרישה לשני החצאים מצמצמת את האינדקס
    # בדיוק ליעדי ריפו שלמים, בדיוק כפי ש-``build_note_target`` מייצר.
    "partialFilterExpression": {
        "title": {"$exists": True},
        "repo_name": {"$exists": True},
        "repo_path": {"$exists": True},
    },
}

#: שמות גרסאות קודמות של אינדקס הריפו. ריק — זו הגרסה הראשונה.
SUPERSEDED_REPO_TITLE_INDEX_NAMES: Tuple[str, ...] = ()


def ensure_title_index(coll: Any) -> bool:
    """יוצר את :data:`ONE_TITLE_PER_BOARD_INDEX`, ומיישב גרסה ישנה שלו.

    ``coll`` הוא אוסף pymongo, אבל הטיפוס אינו מיובא כאן — המודול הזה נשאר
    טהור כדי ש-``mcp_server`` יוכל לייבא ממנו. הקריאות היחידות הן
    ``index_information`` / ``drop_index`` / ``create_index``.

    **הסדר הוא כל העניין: בונים את החדש, ורק אז מפילים את הישן.** מונגו
    אינו יודע לשנות שם של אינדקס, ולכן עדכון "במקום" מחייב את הסדר ההפוך
    — ובין ההפלה לבנייה אין ייחודיות כלל, ושתי בקשות מקבילות יכולות
    להכניס שני שמות זהים לאותו לוח. אז הבנייה החדשה נכשלת, והאכיפה
    נשארת מושבתת לחלוטין. השם הממוספר הוא מה שמאפשר את הסדר הנכון: שני
    אינדקסים על אותם מפתחות עם ``partialFilterExpression`` שונה **מותרים**
    לחיות זה לצד זה (נמדד מול מונגו 7.0.14).

    שני קודי השגיאה שמעצבים את הפונקציה, שניהם נמדדו:
    ``code 85`` — אינדקס עם אותו מפרט בדיוק כבר קיים בשם אחר;
    ``code 86`` — אינדקס באותו שם כבר קיים עם מפרט אחר.

    ומכאן גם הכלל השני: **אינדקס שנושא את המפרט הנכון תחת שם ישן נשאר
    כמו שהוא.** ראו :func:`_enforcing_index_name`.

    :returns: ``True`` רק אחרי **קריאה חוזרת** שמאשרת שהאינדקס במסד תואם
        למפרט. ערך החזרה של כתיבה אינו אימות.
    """
    return _ensure_versioned_unique_index(
        coll, ONE_TITLE_PER_BOARD_INDEX, SUPERSEDED_TITLE_INDEX_NAMES
    )


def ensure_repo_title_index(coll: Any) -> bool:
    """יוצר את :data:`ONE_TITLE_PER_REPO_FILE_INDEX`, באותה משמעת בדיוק.

    אח תאום ל-:func:`ensure_title_index`: אותו רצף "בונה → מאמת בקריאה
    חוזרת → מפיל ישן", אותה החזרה של ``True`` רק אחרי אימות במסד. ראו שם.
    """
    return _ensure_versioned_unique_index(
        coll, ONE_TITLE_PER_REPO_FILE_INDEX, SUPERSEDED_REPO_TITLE_INDEX_NAMES
    )


def _ensure_versioned_unique_index(
    coll: Any, want: Mapping[str, Any], superseded: Tuple[str, ...]
) -> bool:
    """המנוע המשותף מאחורי :func:`ensure_title_index` ו-:func:`ensure_repo_title_index`.

    כל ההיגיון של "בונים את החדש ורק אז מפילים את הישן" חי כאן פעם אחת,
    ושתי הפונקציות הציבוריות רק מזריקות את המפרט ואת רשימת השמות הישנים.
    """
    name = want["name"]
    try:
        info = coll.index_information()
    except Exception:
        info = {}
    if not isinstance(info, Mapping):
        info = {}

    live = _enforcing_index_name(info, want, superseded)
    if live is None:
        # השם הנוכחי תפוס במפרט אחר. זה קורה **רק** אם מישהו שינה את
        # המפרט בלי להעלות את מספר הגרסה בשם — כלומר בדיוק מה שהמספור בא
        # למנוע. כאן אין מוצא: מונגו דוחה ב-``code 86``, ובלי ההפלה
        # האינדקס לעולם לא יתכנס. זה המקום היחיד שנשאר בו חלון בלי
        # ייחודיות, והדרך להימנע ממנו היא להעלות ל-``_v3`` ולא לערוך את
        # ``_v2`` במקום.
        if name in info:
            _drop_index_if_present(coll, name)

        coll.create_index(
            want["keys"],
            name=name,
            unique=want["unique"],
            partialFilterExpression=want["partialFilterExpression"],
        )
        try:
            info = coll.index_information()
        except Exception:
            return False
        if not isinstance(info, Mapping):
            return False
        live = _enforcing_index_name(info, want, superseded)
        if live is None:
            return False

    # **רק עכשיו** — יש אינדקס חי ומאומת, ולכן הפלת השאר אינה פותחת חלון
    # בלי ייחודיות. ``live`` עצמו לעולם אינו מופל.
    for stale in superseded:
        if stale != live and stale in info:
            _drop_index_if_present(coll, stale)
    return True


def _enforcing_index_name(
    info: Mapping[str, Any], want: Mapping[str, Any], superseded: Tuple[str, ...]
) -> Optional[str]:
    """שם האינדקס שאוכף כרגע **בדיוק** את המפרט המבוקש, אם קיים כזה.

    **למה השם אינו חשוב והמפרט כן:** אינדקס שנושא את המפרט הנכון תחת שם
    ישן כבר אוכף את האילוץ במלואו. הפלתו כדי "לסדר" את השם הייתה מפילה
    את האינדקס **היחיד** שאוכף, ורק אז בונה — כלומר פותחת בדיוק את החלון
    שכל המספור בא לסגור, ובלי שום תמורה. לכן הוא נחשב תקין כמו שהוא.

    השם הקנוני נבדק ראשון, כדי שאחרי מיגרציה מלאה לא נשאר תלויים בישן.
    """
    if _index_matches(info.get(want["name"]), want):
        return str(want["name"])
    for stale in superseded:
        if _index_matches(info.get(stale), want):
            return stale
    return None


def title_is_taken(
    coll: Any,
    *,
    user_id: Any,
    board_id: Any,
    title: str,
    exclude_id: Any = None,
) -> bool:
    """האם השם כבר תפוס בלוח — בדיקת **קוד**, לא של המסד.

    **זו אינה החלפה לאינדקס והיא לא נועדה לרוץ בדרך כלל.** האינדקס הוא מה
    שסוגר את המרוץ; שאילתה כאן יכולה תמיד להפסיד לכותב מקביל שנכנס בין
    הבדיקה לכתיבה. היא קיימת בשביל מצב אחד בלבד: כש-:func:`ensure_title_index`
    לא הצליחה לאמת שהאינדקס במסד, ואז הברירה היא בין אכיפה חלקית לבין אפס
    אכיפה — בעוד שהקריאה לשירות **מבטיחה** ``duplicate_title``. הבטחה שאין
    מאחוריה כלום היא הדבר היחיד שגרוע יותר מהתנגשות.

    לכן היא נקראת מאחורי דגל, ובמצב התקין אינה עולה אף שאילתה.
    """
    if not title:
        return False
    query: Dict[str, Any] = {"user_id": user_id, "board_id": board_id, "title": title}
    if exclude_id is not None:
        # ההחרגה שייכת ל**שאילתה**, לא לסינון התוצאה שחזרה. ``find_one``
        # מחזיר מסמך אחד שרירותי, ולכן סינון בדיעבד היה יכול לקבל דווקא
        # את הפתק שאנחנו מעדכנים ולהחזיר "פנוי" — בעוד שפתק אחר עם אותו
        # שם יושב שם ומחכה.
        query["_id"] = {"$ne": exclude_id}
    try:
        return coll.find_one(query, {"_id": 1}) is not None
    except Exception:
        # שאילתה שנכשלה אינה ראיה לכך שהשם פנוי. ראו ``check_note_quota``:
        # באותו ריפו כבר נקבע שכשל בדיקה נסגר ולא נפתח.
        return True


def _drop_index_if_present(coll: Any, name: str) -> None:
    """מפיל אינדקס, ובולע **רק** את המקרה שבו הוא כבר לא שם.

    תהליך מקביל שהספיק להפיל אותו לפנינו אינו תקלה — והחריגה שלו לא
    אמורה לעצור את שאר הרצף.
    """
    try:
        coll.drop_index(name)
    except Exception as exc:  # pragma: no cover - תלוי דרייבר
        if getattr(exc, "code", None) != _INDEX_NOT_FOUND:
            raise


def _index_matches(spec: Any, want: Mapping[str, Any]) -> bool:
    """האם מפרט שנקרא מהמסד תואם למה שביקשנו.

    ``partialFilterExpression`` חוזר כ-``SON``, שהוא תת-מחלקה של ``dict``
    ולכן ההשוואה למילון רגיל תקפה ואינה תלוית סדר (נבדק).
    """
    if not isinstance(spec, Mapping):
        return False
    if spec.get("unique") is not True:
        return False
    if spec.get("partialFilterExpression") != want["partialFilterExpression"]:
        return False
    # ``index_information`` מחזיר את המפתחות כרשימת זוגות
    keys = [(str(f), v) for f, v in (spec.get("key") or [])]
    return keys == [(f, v) for f, v in want["keys"]]


def _clean(value: Any) -> str:
    """מזהה כמחרוזת מנורמלת. ``None``, ``''`` ומחרוזת רווחים — כולם ריקים."""
    return str(value or "").strip()


def normalize_repo_path(value: Any) -> str:
    """נתיב קובץ בריפו, בדיוק בצורה ש-``repo_files`` שומר.

    **היעד אינו "עקביות פנימית" אלא התכנסות לצורה קיימת.** האינדוקסר
    (``services/code_indexer.py``) שומר את ``repo_files.path`` כפי שהוא
    מגיע מ-git — לוכסנים קדימה, בלי ``/`` מוביל. גילוי היתומים משווה את
    ``repo_path`` של הפתק מול המניפסט הזה; אם הצורות לא זהות, ההשוואה
    מחזירה "מיותם" לקובץ שקיים — כשל שקט. לכן הנורמליזציה כאן מתכנסת
    לאותה צורה: ``\\``→``/``, כיווץ ``//``, פתרון ``.``/``..``, והסרת ``/``
    מוביל.

    **רצה בשני הקצוות** — בכתיבה (:func:`build_note_target`) ובקריאה
    (:func:`repo_notes_filter`). נורמליזציה בצד אחד בלבד היא הכשל השקט
    הקלאסי: פתק שנכתב לא-מנורמל לא יימצא לעולם, כי השאילתה מחפשת את הצורה
    המנורמלת.

    **מעבר-מעלה נדחה** ל-``""``. ``../etc/passwd`` אינו נתיב בתוך הריפו,
    ופתק עם ``repo_path`` ריק ייפול ב-:func:`validate_note_target` (``repo``
    דורש את שני חצאיו). כלומר ניסיון traversal לא מייצר פתק, לא זולג לאינדקס.
    """
    raw = str(value or "").strip()
    if not raw:
        return ""

    # ``..`` פנימי שנשאר בתוך הריפו הוא נתיב לגיטימי ונפתר
    # (``webapp/../webapp/app.py`` ← ``webapp/app.py``); רק **בריחה מעל
    # השורש** נפסלת. הכלל נגזר מהמטרה — התכנסות לצורת ``repo_files`` —
    # ולא מפחד מהתו עצמו.
    #
    # הפתרון ידני ולא דרך ``normpath`` בלבד, כי ``normpath`` בולע ``/..``
    # אל השורש: ``/../x`` היה הופך ל-``x``, כלומר בריחה שנראית תמימה.
    # כאן חריגה מעל השורש מותירה ``..`` במחסנית, והנתיב נפסל.
    parts: List[str] = []
    for part in raw.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if not parts:
                return ""  # בריחה אל מעל שורש הריפו
            parts.pop()
            continue
        parts.append(part)

    normalized = "/".join(parts)
    if normalized in ("", "."):
        return ""
    return normalized


#: לכל סוג יעד — קבוצת השדות שמותר לו לשאת. הכלל התכונתי שמחליף מניית
#: צירופים: כל שדה יעד שאינו של הסוג שנבחר הוא זיהום, ונדחה. מי שמוסיף
#: סוג רביעי בעתיד מוסיף שורה כאן, ולא צריך לזכור לעדכן רשימת "צירופים
#: אסורים" בשום מקום אחר.
#:
#: **``archive`` הוא היעד הרביעי, ושדה אחד מתאר אותו: ``archived_at``** — מתי
#: הפתק הועבר לארכיון. אין דגל ``is_archived`` לצד היעד הקודם: מצב הארכיון
#: **הוא** סוג היעד, ולכן פתק אינו יכול להיות "בארכיון וגם בלוח". ההעברה
#: מוחקת את שדות היעד הקודם (:func:`archive_note_update`) — וזה גם מה שמוציא
#: את הפתק מאינדקסי השם הייחודיים, שהפילטר שלהם דורש ``board_id`` או את זוג
#: הריפו, כך שהשם בלוח המקור מתפנה.
TARGET_FIELDS: Dict[str, Tuple[str, ...]] = {
    "file": ("file_id", "scope_id", "file_name"),
    "board": ("board_id",),
    "repo": ("repo_name", "repo_path"),
    "archive": ("archived_at",),
}

#: שדות הזיהוי שקובעים לאיזה סוג הפתק שייך. ``file``/``board``/``archive``
#: נקבעים בשדה אחד; ``repo`` דורש את **שני** חצאיו יחד — ``repo_name`` בלי
#: ``repo_path`` (או להפך) הוא יעד חצוי, לא יעד.
_TARGET_IDENTITY: Dict[str, Tuple[str, ...]] = {
    "file": ("file_id",),
    "board": ("board_id",),
    "repo": ("repo_name", "repo_path"),
    "archive": ("archived_at",),
}


def _is_archive_stamp(value: Any) -> bool:
    """האם הערך הוא חותמת ארכיון — ``datetime``, ושום טיפוס אחר.

    **אותה הגדרה כמו של השאילתות.** :func:`archived_notes_filter` מסנן
    ``{"$type": "date"}``, כי רק הצורה הזו נותנת לאינדקס גבולות הדוקים. אילו
    כאן כל ערך לא ריק היה נחשב, מחרוזת ב-``archived_at`` הייתה הופכת את הפתק
    ל"פתק ארכיון" שאינו מופיע ברשימת הארכיון ואינו נספר בתקרה שלו — כלומר
    פתק שאין דרך להגיע אליו. ככה שתי ההגדרות עונות אותו דבר על כל ערך.
    """
    return isinstance(value, datetime)


#: שדות זיהוי שהנוכחות שלהם נבדקת בטיפוס ולא במחרוזת לא ריקה. כל שדה שאינו
#: כאן נבדק ב-:func:`_clean`, כמו עד היום.
_IDENTITY_PRESENT: Dict[str, Callable[[Any], bool]] = {
    "archived_at": _is_archive_stamp,
}


def _identity_present(doc: Mapping[str, Any], field: str) -> bool:
    """האם שדה הזיהוי ``field`` נוכח במסמך — לפי הבדיקה של השדה הזה."""
    test = _IDENTITY_PRESENT.get(field)
    if test is not None:
        return test(doc.get(field))
    return bool(_clean(doc.get(field)))


def _target_kind(doc: Mapping[str, Any]) -> str:
    """סוג היעד של מסמך — או :class:`NoteTargetError` אם אינו בדיוק אחד.

    ``repo`` דורש את שני חצאיו: חצי אחד בלבד הוא ``repo_target_incomplete``,
    ולא "אין יעד" סתמי — כדי שהשגיאה תסביר למה.
    """
    rname = bool(_clean(doc.get("repo_name")))
    rpath = bool(_clean(doc.get("repo_path")))
    if rname != rpath:
        raise NoteTargetError("repo_target_incomplete")

    present = []
    for kind, identity in _TARGET_IDENTITY.items():
        if all(_identity_present(doc, f) for f in identity):
            present.append(kind)

    if len(present) > 1:
        raise NoteTargetError("note_target_ambiguous")
    if not present:
        raise NoteTargetError("note_target_missing")
    return present[0]


def validate_note_target(doc: Mapping[str, Any]) -> None:
    """מוודא שבמסמך מלא בדיוק יעד אחד — קובץ, לוח, או קובץ בריפו.

    :raises NoteTargetError: אם יש יותר מיעד אחד, אף אחד, או יעד ריפו חצוי.
    """
    _target_kind(doc)


def build_note_target(
    *,
    file_id: Any = None,
    board_id: Any = None,
    scope_id: Optional[str] = None,
    file_name: Optional[str] = None,
    repo_name: Any = None,
    repo_path: Any = None,
    archived_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    """שדות היעד למסמך פתק חדש — אחרי ולידציה, לא לפניה.

    ``scope_id``/``file_name`` הם מושגים של קובץ, ו-``repo_name``/``repo_path``
    של ריפו. ערבוב ביניהם או עם ``board_id`` הוא באג של הקורא ולא קלט שיש
    להשלים בשקט, ולכן נדחה — לא כמניית צירופים אלא ככלל: כל שדה שאינו של
    הסוג שנבחר פוסל.

    ``repo_path`` עובר :func:`normalize_repo_path` **כאן, בכתיבה** — אותה
    פונקציה שרצה בקריאה, כך ששני הקצוות מתכנסים לאותה צורה.

    ``archived_at`` בונה פתק שנולד בארכיון — היום רק שחזור מגיבוי. פתק קיים
    עובר לארכיון בעדכון, דרך :func:`archive_note_update`. ערך שאינו ``datetime``
    נדחה, כי :func:`_is_archive_stamp` לא היה מזהה אותו כיעד.
    """
    if archived_at is not None and not _is_archive_stamp(archived_at):
        raise NoteTargetError("archived_at_must_be_datetime")
    fid = _clean(file_id)
    bid = _clean(board_id)
    rname = _clean(repo_name)
    rpath = normalize_repo_path(repo_path)

    # כל שדה שסופק נכנס לפי נוכחותו-שלו — לא מקונן תחת שדה אחר. כך פתק
    # לוח שקיבל ``scope_id`` נושא אותו בפועל, ובדיקת הזיהום שלמטה תפסול
    # אותו — במקום שהוא יישמט בשקט וההפרה תיעלם.
    target: Dict[str, Any] = {}
    if fid:
        target["file_id"] = fid
    if bid:
        target["board_id"] = bid
    if rname or rpath:
        target["repo_name"] = rname
        target["repo_path"] = rpath
    if scope_id:
        target["scope_id"] = scope_id
    if file_name:
        target["file_name"] = file_name
    if archived_at is not None:
        target["archived_at"] = archived_at

    # כלל הזיהום התכונתי: אחרי שידוע איזה סוג נבחר, כל שדה ב-``target``
    # שאינו ברשימת הסוג פוסל. ``target`` מורכב אך ורק משדות יעד (התוכן,
    # המיקום וכו' מתווספים מאוחר יותר בראוט), ולכן די בסריקה אחת שלו מול
    # ה-allowlist — בלי לעבור על שאר הסוגים, שממילא כל שדותיהם זרים.
    kind = _target_kind(target)
    allowed = set(TARGET_FIELDS[kind])
    for field in target:
        if field not in allowed:
            raise NoteTargetError(f"{kind}_note_cannot_carry_{field}")

    return target


def file_notes_filter(
    user_id: int,
    scope_id: Optional[str],
    related_ids: Optional[List[str]],
    file_id: Any = None,
) -> Dict[str, Any]:
    """שאילתת פתקים של קובץ — משקפת את הלוגיקה שהייתה בראוט.

    פתק לוח אינו יכול להיתפס כאן: אין לו ``scope_id`` ואין לו ``file_id``,
    ושלושת הענפים דורשים אחד מהם.
    """
    query: Dict[str, Any] = {"user_id": int(user_id)}
    criteria: List[Dict[str, Any]] = []
    if scope_id:
        criteria.append({"scope_id": scope_id})
    if related_ids:
        criteria.append({"file_id": {"$in": related_ids}})
    if criteria:
        query["$or"] = criteria
    else:
        query["file_id"] = _clean(file_id)
    return query


def board_notes_filter(user_id: int, board_id: Any) -> Dict[str, Any]:
    """שאילתת פתקים של לוח — ישירה, בלי ``$or`` ובלי מעבר דרך ``code_snippets``.

    ללוח יש ``_id`` יציב, ולכן אין צורך ב-``scope_id``: המנגנון ההוא הוא hash
    של **שם**, וכל קיומו של ``sync_sticky_notes_on_rename`` הוא כדי לרוץ אחרי
    שינויי שם ולתקן. לוח ניתן לשינוי שם בלי שהמזהה שלו יזוז.
    """
    return {"user_id": int(user_id), "board_id": _clean(board_id)}


def any_board_note_filter(user_id: int) -> Dict[str, Any]:
    """שאילתת "פתק על לוח כלשהו" של המשתמש — לשאלה "יש לפחות אחד".

    פתק לוח הוא מה ש-:func:`_target_kind` מזהה כ-``board``: ``board_id`` לא ריק.
    ``$nin: [null, ""]`` מוציא בדיוק את מה שאינו כזה — שדה חסר (פתק קובץ או
    ריפו), ``null`` ומחרוזת ריקה — כי השוואה ל-``null`` תופסת גם שדה חסר
    (נמדד על הייצור, ראו ``docs/testing.rst``). ב-``user_board_idx`` אלה גבולות
    הדוקים: נמדד ב-``explain`` מול ``mongod`` 8.0.4 מקומי (19.10.2026), עם אלף
    פתקי קבצים ובלי פתק לוח — 2 מפתחות ואפס מסמכים; וכשיש פתק לוח, גם על
    הייצור (8.0.34) — מפתח אחד ומסמך אחד.
    """
    return {"user_id": int(user_id), "board_id": {"$nin": [None, ""]}}


def active_notes_filter(user_id: int) -> Dict[str, Any]:
    """הפתקים שנספרים ב-:data:`MAX_NOTES_PER_USER` — כל פתק של המשתמש שאינו בארכיון.

    **המקום היחיד שמגדיר את הספירה הזו.** עד הארכיון כל מסלול יצירה ספר
    ``{"user_id": ...}`` בנוסח משלו, בששה מקומות; תקרה שנספרת אחרת בכל כותב
    היא תקרה שכותב אחד יפר. עכשיו כולם קוראים לכאן, וגם ה-CAS של ההעברה
    לארכיון ("עדיין לא בארכיון") נשען על אותו פילטר.

    **``None`` ולא ``{"$exists": False}``, וזו מדידה ולא טעם.** השוואה ל-``None``
    תופסת גם שדה חסר וגם ``null``, ושניהם נשמרים באינדקס כ-``null`` — ולכן
    ``user_archived_idx`` עונה עליה ב-``COUNT_SCAN`` בלי לקרוא אף מסמך.
    ``$exists: False`` נשען על אותו אינדקס אבל מוסיף ``FETCH`` לכל פתק פעיל,
    כדי להבדיל בין חסר ל-``null``. נעול מול מונגו אמיתי ב-
    ``tests/test_note_archive_mongo.py``. ``null`` מפורש אינו "בארכיון" גם לפי
    :func:`_is_archive_stamp`, ולכן שתי ההגדרות מסכימות עליו.
    """
    return {"user_id": int(user_id), "archived_at": None}


def archived_notes_filter(user_id: int) -> Dict[str, Any]:
    """פתקי הארכיון של המשתמש — לרשימה ולתקרה :data:`MAX_ARCHIVED_NOTES_PER_USER`.

    **``$type: "date"`` ולא ``$exists: True``.** ``date`` נותן לאינדקס
    ``user_archived_idx`` גבולות הדוקים על ``archived_at``, ולכן הרשימה סורקת
    בדיוק את פתקי הארכיון, והספירה היא ``COUNT_SCAN``. ``$exists: True`` כולל
    את ``null``, ומי שנשמר באינדקס כ-``null`` הוא בדיוק כל פתק פעיל — ולכן
    המתכנן קרא את כל הפתקים של המשתמש ומיין אותם בסינון. אותה בדיקה שבה
    :func:`_is_archive_stamp` מזהה את היעד, ונעולה באותו קובץ בדיקות.
    """
    return {"user_id": int(user_id), "archived_at": {"$type": "date"}}


#: סדר רשימת הארכיון — מהחדש לישן לפי זמן ההעברה, ו-``_id`` שובר שוויון כדי
#: שהסדר יהיה יציב בין טעינות. **זהה לסדר המפתחות שאחרי ``user_id`` ב-
#: ``user_archived_idx``**, ולכן המיון מגיע מהאינדקס ולא נעשה בזיכרון.
ARCHIVE_LIST_SORT: Tuple[Tuple[str, int], ...] = (("archived_at", -1), ("_id", -1))


def repo_notes_filter(user_id: int, repo_name: Any, repo_path: Any) -> Dict[str, Any]:
    """שאילתת פתקים של קובץ בריפו — לפי הזוג ``(repo_name, repo_path)``.

    **הנורמליזציה כאן היא אותה פונקציה שרצה בכתיבה** (ראו
    :func:`normalize_repo_path`). זה לא כפל: זה בדיוק מה שמונע את הכשל
    השקט שבו פתק נכתב בצורה אחת ומחופש בצורה אחרת, השאילתה רצה, מחזירה
    אפס, ולא זורקת כלום.

    **אי-דליפה, בשלושה כיוונים:** לפתק ריפו אין ``file_id``, אין ``scope_id``
    ואין ``board_id`` — ולכן :func:`file_notes_filter` ו-
    :func:`board_notes_filter` אינם תופסים אותו. לפתק קובץ/לוח אין
    ``repo_name``, ולכן הוא אינו נתפס כאן. אין דליפה, ולא נדרש שומר —
    בדיוק כמו שנקבע בין קובץ ללוח. מכוסה בטסט.

    **אין ``ref``/ענף במפתח בכוונה.** פתק שנרשם כשהיית על ``main`` חייב
    להופיע גם כשאתה מסתכל על ענף PR — אחרת הוא נעלם בדיוק ברגע שהוא הכי
    נחוץ. המלכודת שייכת לקובץ, לא לענף.
    """
    return {
        "user_id": int(user_id),
        "repo_name": _clean(repo_name),
        "repo_path": normalize_repo_path(repo_path),
    }


def note_search_needle_error(query: str) -> Optional[str]:
    """הסיבה שמחרוזת חיפוש אינה יכולה להפוך ל-``$regex``, כקוד שגיאה — או ``None``.

    **NUL.** ``$regex`` של מונגו דוחה ביטוי שיש בו NUL (``BadValue``: "Regular
    expression cannot contain an embedded null byte" — נמדד מול 8.0.32 מקומי),
    ו-``re.escape`` אינו מבריח אותו. עד אוקטובר 2026 הכותבים מחקו תווי בקרה
    גם מהמחט, וזו הייתה ההגנה היחידה מפני השגיאה הזו — בלי שאיש התכוון לה.
    מאז שהתוכן והמחט נשמרים כמו שנשלחו, השאלה נשאלת כאן, לפני שהשאילתה
    נבנית, ובשני הצרכנים של :func:`note_search_filter` — ``400`` בוובאפ
    ו-``ok: false`` ב-MCP — במקום ``500`` מהמסד. שם היא נבדקת על המחרוזת
    שהגיעה, שממנה נגזרות שתי המחטים. ו-:func:`note_search_filter` שואל אותה
    שוב על כל מחט שהוא הופך ל-``$regex``, ומעלה ``ValueError``, כי
    ``backend.search_notes`` מקבל מחט תוכן נפרדת (``content_query``), וקורא
    שמעביר אותה בלי לבדוק היה מגיע למסד.
    """
    if "\x00" in query:
        return "invalid_query"
    return None


def note_search_filter(
    user_id: int,
    needle: Any,
    *,
    search_content: bool = False,
    content_needle: Any = None,
    color_id: Any = None,
    include_archived: bool = False,
    comment_note_ids: Any = None,
) -> Dict[str, Any]:
    """שאילתת חיפוש פתקים, חוצת היעדים — ובלי הארכיון, אלא אם התבקש.

    האח הרביעי של :func:`file_notes_filter`, :func:`board_notes_filter`
    ו-:func:`repo_notes_filter` — ומאותה סיבה שהם כאן: שאילתה שמורכבת
    בכל צרכן בנפרד היא שאילתה שתיפרד.

    **ה-escaping הוא חלק מהחוזה, לא פרט מימוש.** בלעדיו חיפוש
    ``"config.py"`` היה תופס גם ``configXpy``, ושאילתה כמו ``"a("`` הייתה
    מפילה את מונגו בשגיאת פרסור. יש בריפו מקומות ששכחו זאת; הם אינם
    תקדים. הריכוז כאן מבטיח שראוט ווב עתידי לא יגזור החלטת escaping אחרת.
    הוא חל על **שני** הפרדיקטים, לא רק על הראשון.

    **שני מחטים, כי שני היעדים נשמרו אחרת.** שם עובר קנוניזציה בכתיבה
    (כיווץ רווחים, איחוד לשורה אחת); תוכן נשמר כפי שהוא. לכן ``needle``
    הוא מחט **השם** — קנוני — ו-``content_needle`` הוא מחט **התוכן**,
    שמשמר רווחים ושורות. מחט אחת לשניהם הייתה שוברת בדיוק אחד מהם: מחט
    קנונית מפספסת תוכן רב-שורתי, ומחט גולמית מפספסת שם שנשמר מכווץ —
    כלומר הדלקת הדגל הייתה **מורידה** התאמות-שם במקום להוסיף התאמות-גוף.
    כשלא סופק ``content_needle``, מחט השם משמשת את שניהם.

    ``search_content`` **כבוי כברירת מחדל, ובכוונה.** חיפוש השם נשען על
    ``user_title_idx`` ומחזיר שורות בלי לגעת בגוף הפתק. הרחבתו לתוכן
    מוסיפה פרדיקט שאין עליו אינדקס, ולכן הגוף נסרק.

    **וזה המקום להיזהר במה שנאמר כאן.** הגרסה הקודמת של הדוקסטרינג הזה
    טענה ש-``user_id`` כפרדיקט ראשון חוסם את הסריקה למכסת המשתמש
    (:data:`MAX_NOTES_PER_USER`) "ואינה COLLSCAN". ‏``explain`` על
    השאילתה האמיתית — הפילטר הזה עם ``.sort("updated_at", -1)``, כפי
    ש-``mcp_server.backend.search_notes`` מריץ אותה — הראה משהו אחר:
    התוכנית **הזוכה** בחרה ב-``updated_desc`` (``updated_at`` לבדו),
    כלומר סריקה של כל הפתקים של **כל** המשתמשים לפי סדר עדכון, עם
    ``user_id`` כפילטר שיורי. התוכניות שנשענות על תחילית ``user_id``
    נדחו, כי כל אחת מהן דורשת ``SORT`` חוסם.

    התיאור הישן תיאר את מה שנדחה. מה שמגשר הוא אינדקס שנותן את שניהם —
    ``(user_id, updated_at)`` — ומאז שהוא קיים התחילית והמיון מתקיימים
    יחד. הסריקה חסומה למכסת המשתמש **בזכות האינדקס הזה**, לא בזכות סדר
    הפרדיקטים.

    **פתק בלי שם הוא הסיבה שהדגל קיים.** רוב הפתקים בפועל נכתבים בלי
    כותרת, ולכן היו בלתי-נראים לחיפוש לחלוטין. ``$exists`` על ``title``
    אינו נחוץ לנכונות (רג'קס לעולם אינו תופס שדה חסר) אבל מצהיר על
    הכוונה — ובענף התוכן הוא **אסור**, כי הוא היה מחזיר בדיוק את הפתקים
    שהדגל בא למצוא אל מחוץ לתוצאה.

    **מחט ריקה אינה פרדיקט.** רג'קס ריק תופס הכול, ולכן ענף שהמחט שלו
    ריקה מושמט במקום להפוך לסופג-כול. שתי מחטים ריקות הן שגיאת קורא —
    ``ValueError`` מיידי, כי החלופות גרועות ממנו: ``$or`` ריק נופל במונגו
    בשגיאה עמומה, ושאילתה "תופסת הכול" משיבה תשובה לשאלה שלא נשאלה.

    ``color_id`` **מצטרף, ואינו מחליף.** הוא מסנן ולא מחט: ``$or`` של
    המחטים חייב להתקיים **וגם** הצבע, ולכן הוא נכנס כפרדיקט עצמאי לצד
    ה-``$or`` ולא כענף נוסף בתוכו. ענף בתוך ה-``$or`` היה מחזיר כל פתק
    בצבע הזה גם כשהמילה אינה בו. ``None`` = בלי סינון, ולכן הקוראים
    הקיימים אינם מושפעים; מזהה שאינו בפלטה מעלה ``ValueError``
    מ-:func:`note_color_query`.

    **הארכיון מוסתר כאן, ולא אצל כל קורא.** פתק שעבר לארכיון עזב את המקום
    שבו עבדו עליו, וחיפוש שמחזיר אותו לצד הפתקים הפעילים מחזיר רעש. ההסתרה
    יושבת בפונקציה המשותפת כדי שהוובאפ וה-MCP יחזירו אותו דבר: הסתרה בצרכן
    אחד בלבד הייתה בדיוק שני החיפושים שמתחזים לאחד שהפונקציה הזו נכתבה כדי
    למנוע. התנאי הוא :func:`active_notes_filter` ולא עותק שלו — אותה הגדרה
    של "לא בארכיון" שתקרת המשתמש נספרת לפיה. ``include_archived`` מחזיר את
    פתקי הארכיון לתוצאה, ורק ``True`` עושה את זה: ``"false"`` שהגיע ממקור
    חיצוני הוא אמת לפי ``bool``, והיה חושף את הארכיון דווקא כשביקשו שלא.

    **ההסתרה משנה את התוכנית, ולכן יש לה אינדקס משלה.** בלי
    ``user_archived_updated_idx`` המתכנן בחר ב-``user_archived_idx`` עם ``SORT``
    לשאילתה של מילה נדירה, ושמר אותה במטמון התוכניות — ושאילתה של מילה נפוצה
    רצה אחריה על אותה תוכנית וקראה את כל הפתקים הפעילים במקום עשרים ומשהו.
    הנימוק המלא והמדידה — ליד האינדקס ב-``_QUERY_INDEX_SPECS``.

    **תגובות בשרשורים: ענף שלישי, ``_id``.** התגובות יושבות באוסף אחר (``note_threads``), ולכן
    פילטר על אוסף הפתקים לבדו אינו יכול למצוא תגובה. הקורא מחפש קודם בתגובות
    (``note_threads.search_comments``, לב החיפוש בתגובות של שני הצרכנים) ומעביר כאן את מזהי
    הפתקים שנמצאו — ``comment_note_ids``, מזהים קנוניים (24 תווי hex באותיות קטנות, כמו
    ``note_threads.note_id``). הם נכנסים כענף ב-``$or``, לצד השם והגוף, ולא כתנאי מעליהם — ולכן
    ``user_id``, הסתרת הארכיון והצבע חלים עליהם כמו על כל פגיעה אחרת: שרשור יתום (אין פתק),
    פתק בארכיון כשלא ביקשו ארכיון ופתק בצבע אחר פשוט אינם נמצאים, וכמה תגובות באותו פתק הן
    מזהה אחד. כך התקרה ושורת הסנטינל של הקורא נספרות על פתקים. **רשימה ריקה, או ``None``, אינה
    ענף**, ולכן כשאף תגובה לא תאמה, השאילתה זהה לשאילתה שהייתה כאן לפני הענף — אותה צורה,
    ואותה רשומה במטמון התוכניות. **התגובות הולכות יחד עם הגוף** (הכרעת המשתמש): מזהים בלי
    ``search_content`` הם שגיאת קורא — ``ValueError``, כמו מחט שאינה רג'קס — כי חיפוש לפי שם
    בלבד אינו נוגע בתגובות. מזהה שאינו 24 תווי hex מעלה ``bson.errors.InvalidId``: הוא לא בא מ-
    ``search_comments``.

    .. note::
       התוכן נשמר בדיוק כמו שנשלח, והמחט מגיעה לכאן כמו שהוקלדה — ולכן
       ``&amp;`` מוצא פתק שבו הוקלד ``&amp;``, ולא פתק שבו הוקלד ``&``. עד
       אוקטובר 2026 שני הצדדים עברו ``html.unescape``, ואי אפשר היה לחפש
       ישות בכלל. מחרוזת שאי אפשר להפוך ל-``$regex`` נדחית לפני שמגיעים
       לכאן (:func:`note_search_needle_error`), ומחט כזו שבכל זאת הגיעה מעלה
       ``ValueError`` — כמו שתי מחטים ריקות: שגיאת קורא, ולא שאילתה שהמסד ידחה.
    """
    title_needle = str(needle or "")
    body_needle = (
        str(content_needle if content_needle is not None else title_needle or "")
        if search_content
        else ""
    )
    # כל מחט שנהיית ``$regex`` נבדקת כאן, ולא רק השאילתה בנקודת הכניסה: מחט התוכן
    # יכולה להגיע בנפרד (``content_query`` של ``backend.search_notes``). בלי השם
    # ובלי התוכן בהודעה — היא מגיעה ללוג ולאירוע של הקורא.
    for value in (title_needle, body_needle):
        if note_search_needle_error(value):
            raise ValueError(
                "note_search_filter: a needle that cannot become a $regex reached the "
                "builder (check it with note_search_needle_error first)"
            )
    clauses: List[Dict[str, Any]] = []
    if title_needle:
        clauses.append(
            {"title": {"$exists": True, "$regex": re.escape(title_needle), "$options": "i"}}
        )
    if body_needle:
        clauses.append({"content": {"$regex": re.escape(body_needle), "$options": "i"}})
    if not clauses:
        raise ValueError("note_search_filter: both needles are empty")
    comment_ids = list(comment_note_ids or ())
    if comment_ids:
        if not search_content:
            raise ValueError("note_search_filter: comment matches go with search_content=True")
        from bson import ObjectId  # נטען כאן: המודול טהור בזמן הייבוא

        # ``ObjectId`` הוא הבדיקה: מזהה שאינו 24 תווי hex מעלה ``InvalidId`` — שגיאת קורא.
        # הצורה הקנונית עצמה נבדקה ב-``note_threads.search_comments``, שממנו המזהים באים, ואין
        # כאן עותק שני שלה (המודול ההוא מייבא מכאן, ולא להפך).
        clauses.append({"_id": {"$in": [ObjectId(nid) for nid in sorted(set(comment_ids))]}})

    query: Dict[str, Any] = (
        {"user_id": int(user_id)} if include_archived is True else active_notes_filter(user_id)
    )
    if len(clauses) == 1:
        query.update(clauses[0])
    else:
        query["$or"] = clauses
    if color_id is not None and str(color_id).strip():
        # ``update`` ולא מיזוג ידני: ``note_color_query`` מחזירה מפתח
        # ``color`` בלבד, ואין לו התנגשות עם ``title``/``content``/``$or``.
        query.update(note_color_query(color_id))
    return query


def title_search_filter(user_id: int, needle: Any) -> Dict[str, Any]:
    """חיפוש **לפי שם בלבד** — מעטפת דקה של :func:`note_search_filter`.

    שמורה כדי שהקוראים הקיימים לא ייגעו, ומממשת דרך המשותף כדי ששני
    בוני-שאילתה לא ייווצרו לאותה שאלה.
    """
    return note_search_filter(user_id, needle, search_content=False)


def repo_note_paths_pipeline(user_id: int, repo_name: Any) -> List[Dict[str, Any]]:
    """הנתיבים בריפו שיש עליהם פתקים, עם ספירה לכל נתיב.

    **מפת גילוי, לא תוכן.** :func:`repo_notes_filter` דורש שהקורא כבר ידע
    את הנתיב המדויק — כלומר צריך לדעת איפה הפתק כדי למצוא אותו. הצינור
    הזה סוגר את הלולאה: הוא מחזיר את הנתיבים בלבד, ומשם קוראים לכלי
    הרשימה על נתיב ספציפי.

    **אגרגציה ולא ``distinct`` בכוונה.** אותה מחלקת עלות, אבל הספירה
    מגיעה חינם והופכת את המפה לשימושית — נתיב עם 12 פתקים ונתיב עם אחד
    אינם אותו דבר לקורא.

    ``$match`` נושא ``user_id`` **וגם** ``repo_name``, שהם בדיוק תחילית
    ``user_repo_idx`` (``user_id, repo_name, repo_path``) — ולכן אין כאן
    צורך באינדקס חדש. הצינור **אינו נוגע ב-``content``**: הוא מקבץ לפי
    נתיב וסופר, כלומר עלותו מנותקת מגודל הפתקים.
    """
    return [
        {"$match": {"user_id": int(user_id), "repo_name": _clean(repo_name)}},
        {"$group": {"_id": "$repo_path", "count": {"$sum": 1}}},
        {"$sort": {"_id": 1}},
    ]


#: לכל סוג יעד — שדות הזיהוי שמאפשרים **לחזור אל הפתק**.
#:
#: **אלה בדיוק הארגומנטים של כלי הרשימה המתאים**, וזו האינווריאנטה שהופכת
#: תוצאת חיפוש לשימושית: ``file_name`` נכנס ל-``list_notes``, ``board_id``
#: ל-``list_board_notes``, והזוג ל-``list_repo_notes``.
#:
#: הטבלה נפרדת מ-:data:`TARGET_FIELDS` בכוונה. שם ``file`` כולל גם
#: ``scope_id``, שהוא hash פנימי של שם קובץ — חסר תועלת לקורא, ואסור
#: שיזלוג ככה כאילו הוא מזהה ניווט.
#:
#: לארכיון אין שדות: הוא משטח אחד לכל משתמש, ואין לו כלי רשימה שמקבל
#: ארגומנט. ``{"target": "archive"}`` לבדו אומר איפה הפתק.
NOTE_TARGET_REF_FIELDS: Dict[str, Tuple[str, ...]] = {
    "file": ("file_name", "file_id"),
    "board": ("board_id",),
    "repo": ("repo_name", "repo_path"),
    "archive": (),
}


def note_target_ref(doc: Mapping[str, Any]) -> Dict[str, Any]:
    """זהות היעד של פתק, בצורה שאפשר לנווט לפיה.

    מחזיר ``{"target": <סוג>, <שדות הזיהוי>}``.

    **לעולם אינו זורק.** מסמכים שנוצרו לפני :func:`build_note_target`
    עשויים לא לשאת יעד חוקי כלל, ושורה פגומה אחת אינה אמורה להרוג תוצאת
    חיפוש שלמה. במקרה כזה מוחזר ``"unknown"`` — הצהרה כנה על מה שידוע,
    ולא המצאת יעד.
    """
    try:
        kind = _target_kind(doc)
    except NoteTargetError:
        return {"target": "unknown"}

    ref: Dict[str, Any] = {"target": kind}
    for field in NOTE_TARGET_REF_FIELDS.get(kind, ()):
        value = _clean(doc.get(field))
        if value:
            ref[field] = value
    return ref


def note_target_kind(doc: Mapping[str, Any]) -> str:
    """סוג היעד של פתק — ``file`` / ``board`` / ``repo`` / ``archive`` — או ``"unknown"``.

    אותה הכרעה של :func:`note_target_ref`, בלי שדות הניווט, ולעולם אינה זורקת:
    לקורא שצריך רק להסתעף לפי הסוג (``webapp/boards_ui.note_permalink``). מי
    שמסתעף לפי נוכחות שדה בודד מחזיק עותק שני של הכלל, וסוג חדש — כמו
    הארכיון — היה נופל אצלו לענף הלא נכון.
    """
    try:
        return _target_kind(doc)
    except NoteTargetError:
        return "unknown"


#: שם השדה שמסמן פתק לוח שנעוץ לראש עמוד הקבצים — וזמן הנעיצה, שהוא גם סדר
#: הכרטיסים (הראשון שננעץ ראשון).
#:
#: **לא ``pinned``, בכוונה.** המילה תפוסה פעמיים: ``is-pinned`` בפתקים מסמן את מצבי
#: המיקום ``surface`` ו-``anchored``, ולקבצים יש ``is_pinned`` ו-``pin_order``. שם עם
#: התחילית של המקום שבו הפתק מוצג נמצא ב-``grep`` בלי לערבב את שלושתם.
#:
#: **זה לא יעד.** הפתק נשאר פתק לוח (``TARGET_FIELDS``), והנעיצה היא שדה לצד היעד —
#: היא מוסיפה מקום שבו הפתק נראה, ואינה מוציאה אותו מהלוח.
FILES_PAGE_PIN_FIELD = "files_page_pinned_at"

#: כמה פתקים נעוצים לכל היותר בראש עמוד הקבצים.
#:
#: **תקרה של צורת-תוכן, לא הגנת-משאבים** (ראו :func:`check_note_quota`): כמה כרטיסים בודדים
#: הם "הבא בתור", ולא עוד רשימת פתקים. ולכן היא נקראת תמיד עם ``is_admin=False`` —
#: הפטור לאדמין היה הופך אותה לקבוע מת אצל כל מי שהוא אדמין. מכשיר שנכנסים בו פחות
#: כרטיסים בשורה מוריד אותה עוד (:func:`files_page_pin_limit`), אבל לעולם לא מעלה.
#:
#: **חמישה, ולא ארבעה כמו עד נובמבר 2026** (הכרעת המשתמש): בטאבלט שלו נכנסים בשורה שליד
#: הכותרת חמישה כרטיסים, והתקרה הזו — ולא רוחב המסך — היא שעצרה בארבעה. מסך שנכנסים בו
#: פחות ממשיך להיות מוגבל לפי מה שנכנס בו. הערך עצמו כתוב בעמוד המשתמש
#: (``docs/user/sticky_notes.rst``) ובטסט שמקבע אותו (``tests/test_files_page_pins.py``).
MAX_FILES_PAGE_PINNED_NOTES = 5

#: סדר הכרטיסים: לפי זמן הנעיצה, מהראשון לאחרון, ו-``_id`` שובר שוויון כדי שהסדר יהיה
#: יציב בין טעינות. **זהה לסדר המפתחות שאחרי ``user_id`` ב-``files_page_pinned_idx``**,
#: ולכן המיון מגיע מהאינדקס ולא נעשה בזיכרון.
FILES_PAGE_PINNED_SORT: Tuple[Tuple[str, int], ...] = ((FILES_PAGE_PIN_FIELD, 1), ("_id", 1))


def files_page_pinned_filter(user_id: int) -> Dict[str, Any]:
    """הפתקים הנעוצים לעמוד הקבצים — לרשימה ולספירה של :data:`MAX_FILES_PAGE_PINNED_NOTES`.

    **``$type: "date"`` ולא ``$exists``**, מאותה סיבה כמו ב-:func:`archived_notes_filter`:
    פתק שאינו נעוץ נשמר באינדקס כ-``null``, ורק ``date`` נותן גבולות שמדלגים עליו.

    **ורק פתקים פעילים** (``archived_at: None``, כמו :func:`active_notes_filter`). ההעברה
    לארכיון מוחקת את הנעיצה (:data:`ARCHIVE_DROPPED_PLACEMENT_FIELDS`), ולכן התנאי הזה אינו
    אמור לסנן כלום — הוא שומר על הרשימה גם מפני כותב עתידי שישכח את זה, ועולה לכל היותר
    קריאה של המסמכים הנעוצים עצמם. **התנאי הזה הוא** :func:`active_notes_filter` **עצמה**, ולא
    עותק שלה: שינוי בהגדרה של "פתק פעיל" חל כאן בלי שמישהו יזכור.
    """
    return {**active_notes_filter(user_id), FILES_PAGE_PIN_FIELD: {"$type": "date"}}


def files_page_pin_limit(device_limit: Any, *, given: bool) -> Tuple[int, Optional[str]]:
    """התקרה שחלה על נעיצה מהמכשיר הזה — ``(תקרה, None)`` או ``(0, קוד שגיאה)``.

    ``device_limit`` הוא כמה כרטיסים נכנסים בשורה בעמוד הקבצים **במסך שממנו נועצים**,
    כפי שהדפדפן מדד. מכשיר שנכנסים בו שניים אינו נועץ שלישי — פתק כזה היה מוצג אצלו רק
    כ-"+N" ולעולם לא היה נראה. הערך מגיע מחוץ לתהליך (גוף JSON), ולכן:

    - **לא נשלח** (או ``null``) — :data:`MAX_FILES_PAGE_PINNED_NOTES`. דפדפן שלא מדד עדיין
      את השורה אינו נחסם על ניחוש.
    - **רק ``int`` שאינו ``bool``**, ולא שלילי. ``True`` הוא ``int`` בפייתון, ו-``2.0`` או
      ``"2"`` אינם מה שהלקוח שולח — שניהם ``invalid_device_limit``, ולא המרה שקטה.
    - **מעל התקרה — התקרה.** מכשיר שנכנסים בו עשרה כרטיסים אינו פותח יותר מהתקרה
      (:data:`MAX_FILES_PAGE_PINNED_NOTES`); הערך יכול רק להוריד אותה, ולכן ערך מזויף אינו
      פותח דבר.
    """
    if not given or device_limit is None:
        return MAX_FILES_PAGE_PINNED_NOTES, None
    if isinstance(device_limit, bool) or not isinstance(device_limit, int) or device_limit < 0:
        return 0, "invalid_device_limit"
    return min(device_limit, MAX_FILES_PAGE_PINNED_NOTES), None


# -- החותמת "הוחלט בלעדיך" -----------------------------------------------------
#
# סוכן כותב לפעמים פתק — למשל תוכנית מימוש — ובתוכו החלטות מוצר שהוא קיבל בעצמו, ושהמשתמש עוד לא הכריע עליהן.
# החותמת מסמנת פתק כזה. **הסוכן מדליק אותה** (דרך ה-MCP, בכלי שכותב את הפתק), **ורק המשתמש מכבה אותה** — ידנית,
# מהממשק, אחרי שטיפל בהחלטות. **זה מצב, ולא עריכה:** ההדלקה, ה"נראתה" והכיבוי אינם מזיזים את ``updated_at`` ואינם
# יוצרים גרסה בהיסטוריה (:data:`NOTE_EDIT_FIELDS`), כמו צבע ונעיצה.

#: **מתי הסוכן הדליק את החותמת.** חסר בפתק שאין עליו חותמת. זה מה שהסוכן רואה (``decided_without_you_at`` בתשובות
#: ה-MCP), ולא הזהות של ההדלקה — הזהות היא :data:`DECISION_STAMP_ID_FIELD`.
DECISION_STAMP_FIELD = "decided_without_you_at"

#: **הזהות של ההדלקה** — אסימון חדש בכל הדלקה (:func:`new_decision_stamp_id`). מסך שמציג הדלקה, וכיבוי או "נראתה"
#: שהוא שולח, נוקבים באסימון שהוא הציג (:func:`decision_stamp_shown_filter`), והכתיבה תופסת רק אם זו עדיין אותה הדלקה.
#: אחרת לחיצה על מסך ישן הייתה מכבה החלטות חדשות שהמשתמש עוד לא ראה. זה אותו כלל של תזכורת שנושאת את ``remind_at`` שלה
#: (``note_reminder_state``): פעולה על ישות שיש לה מופעים נוקבת במופע.
#:
#: **למה אסימון ולא הזמן.** הזמן נשמר במילישניות (``file_dates.stored_instant``), ולכן שתי הדלקות באותה מילישנייה —
#: שני סוכנים שמסיימים יחד, או שעונים של שני תהליכים — היו נושאות אותה זהות, וכיבוי ממסך שראה רק את הראשונה היה מכבה
#: גם את השנייה. זה הלקח שכבר כתוב ליד ``write_id`` ב-``ProductionBackend.update_note`` (``mcp_server/backend.py``):
#: חותמת זמן שנקטמת למילישניות אינה ייחודית, ולכן ההוכחה שם נשענת על אסימון שנוצר לכתיבה אחת בלבד.
DECISION_STAMP_ID_FIELD = "decided_without_you_id"

#: **מתי המשתמש ראה את ההדלקה הנוכחית** — בנגיעה הראשונה בפתק, החותמת עוברת מעל הטקסט לשורת השם. חסר כשלא נראתה.
#: מצב ממשק: נשמר בשרת כדי שבטעינה הבאה החותמת לא תחזור מעל הטקסט, ואינו חוזר לסוכן (``_NOTE_FIELDS`` ב-MCP).
DECISION_STAMP_SEEN_FIELD = "decided_without_you_seen_at"

#: **שלושה שדות שמתארים מצב אחד**, ולכן נכתבים **רק מהפונקציות שמתחת**, וכל אחת שומרת שהם עקביים: הדלקה כותבת זמן
#: ואסימון חדשים ומוחקת את "נראתה"; "נראתה" נכתב לבדו, אבל רק על הדלקה שהאסימון שלה הוא זה שהמסך הציג, ושעוד לא נראתה
#: (:func:`decision_stamp_seen_filter`); וכיבוי מוחק את שלושתם. כך לא נשאר "נראתה" בלי חותמת, ולא "נראתה" של הדלקה
#: קודמת על הדלקה חדשה. זה הלקח של התזכורת (``status`` מול ``ack_at`` — ``note_reminder_state``): שדות שכל כותב כותב
#: בנפרד ובנוסח משלו נסחפים. ``tests/test_decision_stamp.py`` נופל על קוד שכותב אחד מהשדות האלה בלי לעבור כאן.
#: **וההעברה לארכיון מוחקת את שלושתם** (:func:`archive_note_update`): הארכיון אינו מקום להחלטות למימוש, ולכן גם פתק
#: שחוזר מהארכיון ללוח חוזר בלי חותמת.
DECISION_STAMP_FIELDS: Tuple[str, ...] = (DECISION_STAMP_FIELD, DECISION_STAMP_ID_FIELD, DECISION_STAMP_SEEN_FIELD)

#: ההיטלה של מצב החותמת — לכל קריאה שהתשובה שלה בונה את החותמת (``_decision_stamp_out`` בוובאפ). אחת, ולא עותק בכל
#: היטלה: :func:`decision_stamp_state` דורש את הזמן ואת האסימון יחד, והיטלה ששכחה את האסימון הייתה מעלימה את החותמת.
DECISION_STAMP_PROJECTION: Dict[str, int] = {field: 1 for field in DECISION_STAMP_FIELDS}

#: הצורה של האסימון — ``uuid4().hex``, כמו ``write_id`` ב-MCP: 32 תווי hex קטנים.
_DECISION_STAMP_ID_RE = re.compile(r"[0-9a-f]{32}")


def new_decision_stamp_id() -> str:
    """אסימון להדלקה אחת — :data:`DECISION_STAMP_ID_FIELD`."""
    return uuid.uuid4().hex


def parse_decision_stamp_id(raw: Any) -> Optional[str]:
    """האסימון שמסך שלח בחזרה — או ``None`` כשלא נשלח (``None`` או מחרוזת ריקה).

    קלט חיצוני (U3): רק מחרוזת בצורה של :func:`new_decision_stamp_id` (``fullmatch``, ולא ניקוי). כל השאר —
    ``ValueError``. **הטיפוס נבדק לפני שהערך נכנס למסנן:** מילון כמו ``{"$ne": ...}`` במקום מחרוזת היה הופך את התנאי
    "אותה הדלקה" לאופרטור של המסד."""
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str) or not _DECISION_STAMP_ID_RE.fullmatch(raw):
        raise ValueError("decision stamp id must be a 32-character lowercase hex string")
    return raw


class StampWrite(NamedTuple):
    """כתיבה של מצב החותמת — ``$set`` ו-``$unset``, תמיד יחד. ראו :data:`DECISION_STAMP_FIELDS`."""

    set_fields: Dict[str, Any]
    unset_fields: Dict[str, Any]

    def as_update(self) -> Dict[str, Dict[str, Any]]:
        """העדכון למונגו — בלי אופרטור ריק (``$set: {}`` נדחה במסד)."""
        update: Dict[str, Dict[str, Any]] = {}
        if self.set_fields:
            update["$set"] = dict(self.set_fields)
        if self.unset_fields:
            update["$unset"] = dict(self.unset_fields)
        return update


def decision_stamp_lit(now: datetime) -> StampWrite:
    """הדלקה — זמן ואסימון חדשים, ו"נראתה" נמחק.

    **גם הדלקה של פתק שהחותמת שלו כבר דולקת היא הדלקה חדשה:** סוכן שמדליק שוב כתב החלטות חדשות, ולכן החותמת חוזרת מעל
    הטקסט גם כשהמשתמש כבר ראה את הקודמת — ואסימון חדש (:func:`new_decision_stamp_id`) גם כשהזמן יצא זהה. הזמן עובר ב-
    ``file_dates.stored_instant`` — ברזולוציה שהמסד שומר — כדי שמה שנכתב הוא מה שנקרא בחזרה.
    """
    return StampWrite(
        set_fields={DECISION_STAMP_FIELD: stored_instant(now), DECISION_STAMP_ID_FIELD: new_decision_stamp_id()},
        unset_fields={DECISION_STAMP_SEEN_FIELD: ""},
    )


def decision_stamp_insert_fields(now: Optional[datetime]) -> Dict[str, Any]:
    """השדות של פתק **חדש** שנולד עם חותמת דולקת — או ``{}`` כשלא ביקשו חותמת (``now`` הוא ``None``).

    מה ש-:func:`decision_stamp_lit` כותב ב-``$set``; ה-``$unset`` שלו אינו רלוונטי למסמך שעוד לא קיים. נפרס לתוך
    מסמך הפתק במסלולי היצירה של ה-MCP (``**decision_stamp_insert_fields(...)``), ולכן הטסט המבני של הגיבוי
    (``tests/test_personal_backup_note_fields.py``) קורא ממנו את המפתחות.
    """
    if now is None:
        return {}
    return dict(decision_stamp_lit(now).set_fields)


def decision_stamp_restored_fields(lit_at: Optional[datetime], seen_at: Optional[datetime]) -> Dict[str, Any]:
    """השדות של פתק **משוחזר מגיבוי** — החותמת ו"נראתה" חוזרים כמו שהיו, ורק במצב שהכתיבות האחרות משאירות.

    שני הזמנים כבר פוענחו מקובץ הגיבוי (``file_dates.parse_backup_time`` — ``None`` על ערך פגום), כי הגיבוי נערך ביד
    בקלות ולכן הוא קלט חיצוני. **"נראתה" בלי חותמת לא נכתב** — אותו אינווריאנט ש-:data:`DECISION_STAMP_FIELDS`
    מבטיח בכל כתיבה אחרת. השחזור קורא לזה רק לפתק שאינו בארכיון: הארכיון מוחק את כולם (:func:`archive_note_update`).
    **האסימון חדש ולא מהגיבוי:** הפתק המשוחזר הוא מסמך חדש, ואין מסך שמחזיק אסימון שלו — ואסימון מהקובץ היה עוד ערך
    שנערך ביד ונכנס למסנן של הכיבוי.
    """
    if not isinstance(lit_at, datetime):
        return {}
    out: Dict[str, Any] = {
        DECISION_STAMP_FIELD: stored_instant(lit_at),
        DECISION_STAMP_ID_FIELD: new_decision_stamp_id(),
    }
    if isinstance(seen_at, datetime):
        out[DECISION_STAMP_SEEN_FIELD] = stored_instant(seen_at)
    return out


def decision_stamp_seen(now: datetime) -> StampWrite:
    """"נראתה" — **השדה היחיד שנכתב לבדו**, ולכן רק עם :func:`decision_stamp_seen_filter`: אותה הדלקה, ועוד לא נראתה."""
    return StampWrite(set_fields={DECISION_STAMP_SEEN_FIELD: stored_instant(now)}, unset_fields={})


def decision_stamp_cleared() -> StampWrite:
    """כיבוי — כל השדות נמחקים (:data:`DECISION_STAMP_FIELDS`). רק על ההדלקה שהמסך הציג
    (:func:`decision_stamp_shown_filter`)."""
    return StampWrite(set_fields={}, unset_fields={field: "" for field in DECISION_STAMP_FIELDS})


def decision_stamp_shown_filter(stamp_id: str) -> Dict[str, Any]:
    """התנאי של כיבוי: החותמת היא עדיין ההדלקה שהמסך הציג. ``stamp_id`` כבר עבר :func:`parse_decision_stamp_id`."""
    return {DECISION_STAMP_ID_FIELD: stamp_id}


def decision_stamp_seen_filter(stamp_id: str) -> Dict[str, Any]:
    """התנאי של "נראתה": אותה הדלקה, ועוד לא נראתה — לחיצה כפולה או לשונית שנייה אינן כותבות שוב.

    ``{SEEN: None}`` במונגו תופס גם שדה חסר וגם ``null``
    (https://www.mongodb.com/docs/manual/tutorial/query-for-null-fields/): "נראתה" נמחק ב-``$unset`` ולעולם אינו
    נכתב כ-``null``, ולכן כאן זה "השדה חסר"."""
    return {**decision_stamp_shown_filter(stamp_id), DECISION_STAMP_SEEN_FIELD: None}


class DecisionStamp(NamedTuple):
    """מצב החותמת של פתק, כמו שנקרא מהמסד."""

    #: זמן ההדלקה, או ``None`` כשאין חותמת.
    lit_at: Optional[datetime]
    #: האם ההדלקה הזו נראתה. תמיד ``False`` כשאין חותמת.
    seen: bool
    #: האסימון של ההדלקה (:data:`DECISION_STAMP_ID_FIELD`), או ``None`` כשאין חותמת.
    stamp_id: Optional[str] = None


def decision_stamp_state(doc: Mapping[str, Any]) -> DecisionStamp:
    """המצב, מתוך מסמך הפתק. **חותמת היא זמן (``datetime`` בלבד) ואסימון תקין יחד** — כמו ``archived_at``
    (``_is_archive_stamp``): ערך מסוג אחר בשדה הוא מסמך פגום, וחותמת בלי אסימון הייתה חותמת שאי אפשר לכבות (הכיבוי
    נוקב באסימון). "נראתה" בלי חותמת דולקת אינו "נראתה" — הכתיבות מונעות את המצב הזה (:data:`DECISION_STAMP_FIELDS`),
    והקריאה אינה סומכת על זה."""
    lit_at = doc.get(DECISION_STAMP_FIELD)
    stamp_id = doc.get(DECISION_STAMP_ID_FIELD)
    token = isinstance(stamp_id, str) and _DECISION_STAMP_ID_RE.fullmatch(stamp_id) is not None
    if not isinstance(lit_at, datetime) or not token:
        return DecisionStamp(lit_at=None, seen=False)
    return DecisionStamp(
        lit_at=lit_at, seen=isinstance(doc.get(DECISION_STAMP_SEEN_FIELD), datetime), stamp_id=stamp_id,
    )


#: **הפתק עצמו — התוכן והשם.** שינוי באחד מהם הוא עריכה של הפתק, ורק עריכה מקדמת את
#: ``updated_at``. השדה הזה הוא "עודכן לאחרונה": "פתקים אחרונים" בדשבורד, החיפוש בוובאפ
#: ובשרת ה-MCP והייצוא לגיבוי ממיינים לפיו, ובוובאפ הוא גם האסימון שמונע דריסה בין לשוניות
#: (``prev_updated_at``). כל השאר — מיקום, גודל, מזעור ופתיחה, צבע, מצב ההצמדה, עוגן ושורה,
#: נעיצה לעמוד הקבצים, החותמת "הוחלט בלעדיך" (:data:`DECISION_STAMP_FIELDS`), העברה לארכיון, שינוי שם של הקובץ
#: ומעבר בין לוחות — הוא תצוגה, סימון או מקום,
#: ואינו "עדכון". זה הקו של ``code_snippets.updated_at`` (``docs/database/detailed-schema.rst``).
#: עד נובמבר 2026 כל כתיבה קידמה אותו, ופתק שרק נפתח ממזעור קפץ לראש "פתקים אחרונים".
NOTE_EDIT_FIELDS: Tuple[str, ...] = ("content", "title")


class NoteUpdate(NamedTuple):
    """עדכון של פתק אחרי :func:`drop_unchanged_edits` — מה לכתוב, ואילו שדות עריכה באמת משתנים."""

    set_fields: Dict[str, Any]
    unset_fields: Dict[str, Any]
    #: שדות מ-:data:`NOTE_EDIT_FIELDS` שהעדכון משנה. ריק ⇒ העדכון אינו עריכה, ו-``updated_at`` לא זז.
    edited: Tuple[str, ...]


def drop_unchanged_edits(
    stored: Mapping[str, Any],
    set_fields: Mapping[str, Any],
    unset_fields: Optional[Mapping[str, Any]] = None,
) -> NoteUpdate:
    """מוציא מעדכון של פתק את שדות העריכה שאינם משנים דבר, ומחזיר אילו כן משנים.

    **המקום היחיד שמחליט אם כתיבה היא עריכה.** כל מי שמעדכן פתק קיים — ``update_note`` ו-
    ``batch_update_notes`` בוובאפ, ``ProductionBackend.update_note`` ב-MCP — קורא לכאן, ומקדם את
    ``updated_at`` רק כש-``edited`` אינו ריק (:data:`NOTE_EDIT_FIELDS`).

    * ``stored`` הוא הפתק כמו שנקרא ממש לפני הכתיבה. שדה עריכה ב-``set_fields`` ששווה לערך
      שבו **יוצא מהעדכון**, ולא רק אינו נספר: הלקוח מאחד שמירות, ושמירה של מזעור או של מיקום
      יכולה לשאת איתה את אותו תוכן. בלי ההוצאה היא הייתה כותבת בחזרה תוכן שנקרא לפני רגע, וכותב
      מקביל ששינה את התוכן בין הקריאה לכתיבה היה מאבד את השינוי שלו.
    * ``$unset`` של שדה עריכה **שאינו במסמך כלל יוצא מהעדכון**, מאותה סיבה: אין מה למחוק, וכתיבה
      על סמך הקריאה הייתה מוחקת שם שכותב מקביל נתן בין הקריאה לכתיבה. שדה שקיים במסמך נשאר
      ב-``$unset`` גם כשהערך שלו ``""`` או ``null`` — אינדקסי השם מסננים ב-``$exists``, ושני פתקים עם
      ``title: ""`` היו מתנגשים בהם (:func:`normalize_note_title`) — אבל נספר כעריכה רק כשיש בו ערך:
      מחיקה של שם ריק אינה משנה דבר שאפשר לראות.
    * **ההחלטה נשענת על הקריאה, בלי CAS, וזה מכוון.** אם כותב מקביל שינה את התוכן בין הקריאה
      לכתיבה, תוכן שונה מהשמור נכתב ו-``updated_at`` מתקדם — וזה נכון, כי התוכן באמת משתנה. המקרה
      היחיד שבו ההחלטה מחטיאה הוא כשהכותב המקביל כתב בדיוק את אותו ערך חדש: אז ``updated_at``
      מתקדם פעם שנייה, באותו רגע בערך שבו הכותב ההוא כבר קידם אותו.
    """
    to_set = dict(set_fields)
    to_unset = dict(unset_fields or {})
    edited: List[str] = []
    for field in NOTE_EDIT_FIELDS:
        if field in to_set:
            if to_set[field] == stored.get(field):
                del to_set[field]
            else:
                edited.append(field)
        elif field in to_unset:
            if field not in stored:
                del to_unset[field]
            elif stored.get(field) not in (None, ""):
                edited.append(field)
    return NoteUpdate(set_fields=to_set, unset_fields=to_unset, edited=tuple(edited))


#: שדות שאינם שדות יעד, אבל מתארים **מיקום על היעד הקודם**: מצב ההצמדה של לוח
#: וריפו, העוגן לשורה או לכותרת של פתק קובץ, והנעיצה לעמוד הקבצים
#: (:data:`FILES_PAGE_PIN_FIELD`) — פתק שהועבר לארכיון יורד מהנעיצה. בארכיון אין להם
#: משמעות, ולכן ההעברה מוחקת אותם יחד עם שדות היעד — אחרת ``codekeeper_get_note`` היה
#: מחזיר על פתק ארכיון ``line_start: 12`` של קובץ שהוא כבר אינו יושב עליו.
#: הגודל (``width``/``height``) נשאר: הוא של הפתק עצמו, והפתק נפתח בו גם
#: בארכיון.
ARCHIVE_DROPPED_PLACEMENT_FIELDS: Tuple[str, ...] = (
    "mode", "anchor_id", "anchor_text", "line_start", "line_end", FILES_PAGE_PIN_FIELD,
)


def archive_note_update(*, archived_at: datetime, title: str) -> Dict[str, Any]:
    """העדכון שמעביר פתק לארכיון — ``$set`` ו-``$unset`` לאותה ``update_one``.

    **"ארכיון הוא יעד חדש", ולכן שדות היעד הקודם נמחקים.** הרשימה נגזרת
    מ-:data:`TARGET_FIELDS` — כל שדה של כל סוג שאינו ``archive`` — ולא נמנית
    כאן ביד: סוג יעד חמישי נמחק בהעברה בלי שמישהו יזכור לעדכן את הפונקציה.
    בלי המחיקה הפתק היה נושא שני יעדים (:func:`_target_kind` עונה
    ``note_target_ambiguous``), ו-``board_id`` שנשאר היה משאיר אותו באינדקס
    השם הייחודי של הלוח — כלומר השם בלוח המקור היה נשאר תפוס.

    ``title`` כבר עבר את :func:`resolve_archive_title`: הארכיון מנווט לפי
    שם, ופתק בלי שם אינו עובר. שם ריק או שאינו קנוני כאן הוא באג של הקורא,
    ולכן נדחה ולא נשלם בשקט.

    **``updated_at`` אינו זז, גם כשהשם ניתן בהעברה.** העברה לארכיון היא מעבר מקום ולא עריכה
    (:data:`NOTE_EDIT_FIELDS`), ורשימת הארכיון ממוינת לפי ``archived_at``. עד נובמבר 2026 העדכון
    קבע ``updated_at = archived_at``, והפתק קפץ לראש "פתקים אחרונים".
    """
    if not _is_archive_stamp(archived_at):
        raise NoteTargetError("archived_at_must_be_datetime")
    if not isinstance(title, str) or not title or normalize_note_title(title) != title:
        raise NoteTargetError("archive_title_required")
    unset: Dict[str, str] = {}
    for kind, fields in TARGET_FIELDS.items():
        if kind == "archive":
            continue
        for field in fields:
            unset[field] = ""
    for field in ARCHIVE_DROPPED_PLACEMENT_FIELDS:
        unset[field] = ""
    # החותמת "הוחלט בלעדיך" — הארכיון אינו מקום להחלטות למימוש (:data:`DECISION_STAMP_FIELDS`). השדות נמחקים מאותה
    # רשימה שהכיבוי מוחק, ולכן לא נשאר "נראתה" בלי חותמת.
    unset.update(decision_stamp_cleared().unset_fields)
    return {
        "$set": {"archived_at": archived_at, "title": title},
        "$unset": unset,
    }


def resolve_archive_title(requested: Any, current: Any, *, requested_given: bool) -> Tuple[str, Optional[str]]:
    """השם שהפתק יישא בארכיון — או קוד שגיאה. מחזיר ``(שם, None)`` או ``("", קוד)``.

    הארכיון מנווט לפי שם, ולכן **פתק בלי שם אינו עובר**:

    - **הבקשה נשאה שם** (``requested_given``) — הוא קובע, גם כשלפתק כבר יש
      שם: זה מה שהמשתמש אישר בחלון. ריק, או שאינו מחרוזת (ערך מגוף JSON
      יכול להיות כל טיפוס), הוא ``title_required``. ארוך מ-:data:`MAX_NOTE_TITLE`
      הוא ``title_too_long`` — **סירוב ולא חיתוך**: שם שנחתך בשקט אינו השם
      שהמשתמש אישר. השדה בחלון מוגבל לאותו אורך, כך שזה קורה רק ללקוח אחר.
    - **בלי שם בבקשה** — השם הקיים של הפתק, או ``title_required`` כשאין.

    האורך נמדד על :func:`canonical_title_text`, כלומר בנקודות קוד ואחרי
    כיווץ הרווחים — אותה צורה שנשמרת.
    """
    if requested_given:
        text = canonical_title_text(requested)
        if not text:
            return "", "title_required"
        if len(text) > MAX_NOTE_TITLE:
            return "", "title_too_long"
        return text, None
    existing = normalize_note_title(current)
    if not existing:
        return "", "title_required"
    return existing, None


# ---------------------------------------------------------------------------
# העברה ללוח — מלוח אחר, מהארכיון, או של פתק שהלוח שלו נמחק
# ---------------------------------------------------------------------------

#: כמה שמות מועמדים נבדקים בשאילתה אחת, כשהשם של פתק שעובר ללוח כבר תפוס שם
#: (``note_boards.move_note_to_board``): השם עצמו ועוד הסיומות שאחריו, בשאילתת ``$in`` אחת על
#: ``(user_id, board_id, title)`` — המפתחות של האינדקס הייחודי של הלוח. לוח שכל המועמדים תפוסים בו
#: מקבל שאילתה נוספת לסבב הבא, ולכן המספר משפיע על כמות הסבבים ולא על הנכונות.
TITLE_SUFFIX_BATCH = 32


def title_with_suffix(base: Any, n: int) -> str:
    """השם ``base`` עם הסיומת ``" (n)"`` — לפתק שעובר ללוח שבו השם שלו כבר תפוס (הכרעת המשתמש, דצמבר 2026).

    * **רווח תמיד לפני הסוגריים**, ושם שכבר נגמר ב-"(2)" מקבל סיומת נוספת ("שם (2) (2)") ולא מספור
      מחדש: הפונקציה אינה מפרשת את השם, ולכן שם שבמקרה נגמר בסוגריים עם מספר אינו מאבד אותם.
    * **התקרה היא** :data:`MAX_NOTE_TITLE` **כולל הסיומת.** כשהשם עם הסיומת ארוך ממנה, מקצרים את השם
      המקורי ולא את הסיומת, ומורידים רווח שנשאר בסוף הקיצוץ — כדי שהתוצאה תהיה קנונית
      (:func:`canonical_title_text`) כמו כל שם שנשמר. האורך בנקודות קוד, כמו בכל מדידה של שם
      (:func:`normalize_note_title`), ולא בבתים (H6).
    * ``n`` הוא 2 ומעלה: 1 הוא השם עצמו, בלי סיומת (:func:`title_candidates`). שם ריק אינו מקבל
      סיומת — לפתק בלי שם אין התנגשות, כי :data:`ONE_TITLE_PER_BOARD_INDEX` מכיל רק פתקים שיש להם שם.
    """
    if isinstance(n, bool) or not isinstance(n, int) or n < 2:
        raise ValueError(f"title suffix must be an int >= 2, got {n!r}")
    text = canonical_title_text(base)
    if not text:
        raise NoteTargetError("title_suffix_needs_title")
    suffix = f" ({n})"
    room = MAX_NOTE_TITLE - len(suffix)
    # **לפני החיתוך**: ``text[:room]`` עם ``room`` שלילי חותך מהסוף ולא נותן "כלום", ושם עם סיומת ארוכה מהתקרה
    # היה עובר הלאה. סיומת כזו אינה קורית ב-``MAX_TITLE_SUFFIX`` של ``note_boards``, אבל הפונקציה אינה נשענת על הקורא.
    if room <= 0:
        raise NoteTargetError("title_suffix_too_long")
    if len(text) > room:
        text = text[:room].rstrip()
    if not text:
        raise NoteTargetError("title_suffix_too_long")
    return f"{text}{suffix}"


def title_candidates(base: Any, first: int, count: int) -> List[str]:
    """השמות שנבדקים לפתק שעובר ללוח, לפי הסדר — ``count`` שמות מ-``first`` והלאה.

    ``first`` הוא 1 לשם עצמו (בלי סיומת), ו-2 ומעלה לסיומת של :func:`title_with_suffix`.
    """
    if isinstance(first, bool) or not isinstance(first, int) or first < 1:
        raise ValueError(f"first candidate must be an int >= 1, got {first!r}")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError(f"candidate count must be an int >= 1, got {count!r}")
    text = canonical_title_text(base)
    if not text:
        raise NoteTargetError("title_suffix_needs_title")
    return [text if n == 1 else title_with_suffix(text, n) for n in range(first, first + count)]


#: שדות המיקום שהעברה ללוח יכולה לקבוע מחדש — המיקום, הגודל ומצב המיקום של פתק חדש בלוח היעד
#: (הכרעת המשתמש, דצמבר 2026). ההעברה מהממשק שולחת אותם; מחיקת לוח והחזרת יתומים אינן שולחות
#: אותם, והפתק נשאר במקום ובגודל שלו, כמו עד היום. שדה שאינו כאן נדחה ב-:func:`board_move_update`.
BOARD_MOVE_PLACEMENT_FIELDS: Tuple[str, ...] = ("position_x", "position_y", "width", "height", "mode")


def board_move_update(
    *,
    board_id: Any,
    title: Optional[str] = None,
    placement: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """העדכון שמעביר פתק **קיים** ללוח — ``$set`` ו-``$unset`` לאותה כתיבה.

    שלושה מסלולים כותבים אותו, דרך ``note_boards``: ההעברה מהממשק (מלוח או מהארכיון), מחיקת לוח
    (הפתקים עוברים ללוח ברירת המחדל), והחזרה של פתקים שהלוח שלהם כבר אינו קיים.

    * **שדות היעד דרך** :func:`build_note_target`, כמו בכל כתיבה של יעד. ושדות היעד של כל סוג אחר
      נמחקים — **נגזר מ-**:data:`TARGET_FIELDS`, כמו ב-:func:`archive_note_update` ומאותה סיבה: פתק
      שחוזר מהארכיון מאבד את ``archived_at``, ויעד שיתווסף בעתיד יימחק בלי שמישהו יזכור אותו. בפתק
      שכבר על לוח המחיקה אינה משנה דבר.
    * ``title``: ``None`` — השם לא משתנה. מחרוזת — השם שנבחר (``note_boards`` בוחר אותו כשהשם תפוס
      בלוח היעד), וחייבת להיות קנונית ובתוך :data:`MAX_NOTE_TITLE`; אחרת זה באג של הקורא, ונדחה.
      ``""`` — השדה נמחק: שם ריק אינו נשמר כ-``""`` (:func:`normalize_note_title`).
    * ``placement``: שדות מתוך :data:`BOARD_MOVE_PLACEMENT_FIELDS` בלבד. הערכים כבר עברו את הגבולות
      של הקורא (``note_position_fields``, ``note_size_fields``, :func:`is_valid_board_mode`).
    * **בלי** ``updated_at``: מעבר בין לוחות אינו עריכה (:data:`NOTE_EDIT_FIELDS`), גם כשהשם קיבל
      סיומת — כמו שם שניתן בהעברה לארכיון (:func:`archive_note_update`).
    * **הנעיצה לעמוד הקבצים אינה נוגעת** (:data:`FILES_PAGE_PIN_FIELD`): פתק לוח נשאר פתק לוח, והנעיצה
      היא שדה לצד היעד. בפתק שחוזר מהארכיון היא כבר נמחקה בהעברה לשם.
    """
    to_set: Dict[str, Any] = dict(build_note_target(board_id=board_id))
    to_unset: Dict[str, str] = {}
    for kind, fields in TARGET_FIELDS.items():
        if kind == "board":
            continue
        for field in fields:
            to_unset[field] = ""
    if title is not None:
        if not isinstance(title, str) or normalize_note_title(title) != title:
            raise NoteTargetError("board_move_title_not_canonical")
        if title:
            to_set["title"] = title
        else:
            to_unset["title"] = ""
    for field, value in dict(placement or {}).items():
        if field not in BOARD_MOVE_PLACEMENT_FIELDS:
            raise NoteTargetError(f"board_move_cannot_set_{field}")
        if field == "mode" and not is_valid_board_mode(value):
            raise NoteTargetError("board_move_invalid_mode")
        to_set[field] = value
    return {"$set": to_set, "$unset": to_unset}


def mirrored_repo_names(db: Any) -> Optional[set]:
    """שמות הריפואים הממוררים, או ``None`` אם השאילתה נכשלה.

    ``None`` אינו "אין ריפואים": הוא נבדל ממנו בכוונה, כי קריאה שנכשלה
    אינה ראיה שהריפו נעלם. מי שקורא מסמן יתומים רק כשיש לו רשימה אמיתית.
    """
    try:
        names = db.repo_metadata.distinct('repo_name')
    except Exception:
        return None
    if not isinstance(names, (list, tuple, set)):
        return None
    return {str(n) for n in names if n}


def repo_file_exists(db: Any, repo_name: str, repo_path: str) -> Optional[bool]:
    """האם הנתיב קיים בעץ הריפו הממורר, או ``None`` בכשל שאילתה.

    ההשוואה היא מול ``repo_files``, שנתיביו נשמרים בצורת git הגולמית —
    ולכן ``repo_path`` שהגיע לכאן כבר עבר :func:`normalize_repo_path`,
    שמתכנס בדיוק לאותה צורה. בלי ההתכנסות הזו קובץ קיים היה מסומן כמיותם.

    **שם השדה הוא ``path``, לא ``repo_path``** — כך ``services/code_indexer``
    כותב אותו. מי ש"יסדר" את זה לשם אחיד יגרום לכל קובץ להיראות מיותם,
    ולכל יצירת פתק להיחסם, בלי שום שגיאה. מכוסה בטסט.

    **מקבל את ידית המסד ולא אוסף**, בשונה מ-:func:`title_is_taken`: הידע
    שמרוכז כאן הוא המיפוי מיעד פתק אל המניפסט, וזה שתי עובדות — האוסף
    **וגם** שם השדה. העברת אוסף הייתה משאירה את השנייה משוכפלת אצל כל קורא.
    """
    try:
        doc = db.repo_files.find_one({'repo_name': repo_name, 'path': repo_path}, {'_id': 1})
    except Exception:
        return None
    return doc is not None


def repo_title_is_taken(
    coll: Any,
    *,
    user_id: Any,
    repo_name: Any,
    repo_path: Any,
    title: str,
    exclude_id: Any = None,
) -> bool:
    """האם השם כבר תפוס על אותו קובץ בריפו — אח תאום ל-:func:`title_is_taken`.

    אותו תפקיד ואותה משמעת, כולל הכלל שקובע את הכיוון בכשל: **שאילתה
    שנכשלה אינה ראיה שהשם פנוי**, ולכן מחזירים ``True``.
    """
    if not title:
        return False
    query: Dict[str, Any] = {
        "user_id": user_id,
        "repo_name": _clean(repo_name),
        "repo_path": normalize_repo_path(repo_path),
        "title": title,
    }
    if exclude_id is not None:
        query["_id"] = {"$ne": exclude_id}
    try:
        return coll.find_one(query, {"_id": 1}) is not None
    except Exception:
        return True


def normalize_mode(value: Any, default: str = DEFAULT_BOARD_MODE) -> str:
    """מצב מיקום חוקי, או ברירת המחדל. לא זורק — ולכן מתאים לקלט משתמש."""
    candidate = _clean(value).lower()
    return candidate if candidate in NOTE_MODES else default


def is_valid_mode(value: Any) -> bool:
    """``True`` רק לערך שנמצא ב-:data:`NOTE_MODES`. לשימוש בוולידציה שדוחה 400."""
    return _clean(value).lower() in NOTE_MODES


def is_valid_board_mode(value: Any) -> bool:
    """``True`` רק למצב שפתק לוח רשאי להיות בו.

    נפרד מ-:func:`is_valid_mode` בכוונה: ``anchored`` חוקי לפתק קובץ אבל
    לא לפתק לוח. אימות עם הפונקציה הכללית היה מקבל ``anchored`` מה-API
    ומייצר פתק שמחשב ``top`` מול עוגן שאינו קיים — כלומר פתק שנעלם.
    """
    return _clean(value).lower() in BOARD_NOTE_MODES


def check_note_quota(existing: Optional[int], cap: int, *, is_admin: bool = False) -> None:
    """אכיפת תקרת פתקים. אדמין פטור.

    ``existing=None`` פירושו שהספירה נכשלה — ואז **דוחים**. זו הנקודה שבה
    ההתנהגות כאן נבדלת במכוון מ-``mcp_server/backend``, שמתייחס לכשל ספירה
    כאילו אין פתקים ומעביר את היצירה. תקרה שנפתחת לרווחה בדיוק כשהמסד
    מתקשה היא לא תקרה.

    :raises NoteQuotaError: בחריגה, או כשהספירה אינה ידועה.
    """
    if is_admin:
        return
    if existing is None:
        raise NoteQuotaUnknown("note_quota_unknown")
    if int(existing) >= int(cap):
        raise NoteQuotaExceeded("note_quota_exceeded")


# ---------------------------------------------------------------------------
# צבע הפתק — פלטה סגורה, ומזהה יציב במקום hex
# ---------------------------------------------------------------------------

#: הפלטה הסגורה של צבעי הפתקים — **מקור האמת היחיד**, ושלושת הכותבים
#: (``webapp``, ``mcp_server``, ``services``) קוראים ממנה.
#:
#: **מה שנשמר במסד הוא המפתח, לא ה-**\ ``hex``. הנימוק הוא עלות השינוי
#: הבא: החלפת גוון, או הוספת משמעות לצבע ("דחוף"), נוגעת בשורה אחת כאן
#: ואף פתק אינו צריך מיגרציה. שמירת ``hex`` הופכת כל שינוי כזה למיגרציה
#: על כל הפתקים של כל המשתמשים.
#:
#: **הצהוב הקיים הוא צבע בפלטה, ולא גוון היסטורי של אחר.** ``#FFFFCC``
#: היה ברירת המחדל של הפתקים מאז ומתמיד, ולכן כמעט כל פתק שקיים היום
#: נושא אותו. הוא מקבל עיגול משלו בבורר, וממשיך להיות ברירת המחדל —
#: וכך **אף פתק קיים אינו משנה מראה**, ובכל זאת כולם בתוך הפלטה וניתנים
#: לסינון. הוא ו-``yellow_light`` הם שני גוונים קרובים אך נפרדים, בדיוק
#: כמו שני צבעים אחרים.
#:
#: ``legacy`` הוא מה שיחסוך את המיגרציה **הבאה**: גוונים שמזהה נשא
#: בעבר, שממשיכים להתמפות אליו. הוא ריק היום בכוונה — אין כאן גוון
#: שהוחלף. **מי שמחליף גוון בעתיד מוסיף את הישן לשורה שלו**, ובזה
#: המיגרציה נגמרת.
#:
#: הסדר כאן הוא סדר התצוגה בבורר — ``dict`` בפייתון שומר סדר הכנסה,
#: ו-:data:`NOTE_COLOR_ORDER` נגזר ממנו כדי שלא תיווצר רשימה שנייה
#: שיכולה להיסחף. הצהוב הקיים ראשון כי הוא ברירת המחדל, והשנהב מיד
#: אחרי שני הצהובים, כדי שהגוונים הצהבהבים יישבו יחד בבורר.
NOTE_COLORS: Dict[str, Dict[str, Any]] = {
    "yellow": {"hex": "#ffffcc", "label": "צהוב", "legacy": ()},
    "yellow_light": {"hex": "#ffffba", "label": "צהוב בהיר", "legacy": ()},
    "ivory": {"hex": "#fffff0", "label": "שנהב", "legacy": ()},
    "green_light": {"hex": "#dbffe3", "label": "ירוק בהיר", "legacy": ()},
    "orange_light": {"hex": "#ffeddb", "label": "כתום בהיר", "legacy": ()},
    "blue_light": {"hex": "#f0f8ff", "label": "כחול בהיר", "legacy": ()},
    "purple_light": {"hex": "#f5ecfe", "label": "סגול בהיר", "legacy": ()},
    "pink_light": {"hex": "#ffdbdf", "label": "ורוד בהיר", "legacy": ()},
}

#: סדר התצוגה בבורר, נגזר מ-:data:`NOTE_COLORS` ולא מוקלד שנית.
NOTE_COLOR_ORDER: Tuple[str, ...] = tuple(NOTE_COLORS)

#: ברירת המחדל לפתק חדש, וגם הנפילה כשהערך שהגיע אינו ניתן לפענוח.
#: **הצהוב הקיים** — פתק חדש נולד בדיוק בצבע שפתקים נולדו בו תמיד.
DEFAULT_NOTE_COLOR_ID = "yellow"

#: הצורות שהתקבלו כ-``hex`` מאז ומתמיד. **הטווח ``3,8`` נשמר בכוונה**
#: ואינו מצומצם כאן: ``mcp_server/handlers`` קיבל אותו, ולכן צמצום היה
#: דוחה ערכים שכבר יושבים במסד ומופיעים בגיבויים.
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{3,8}$")


def normalize_color_hex(value: Any) -> str:
    """``hex`` בצורה קנונית אחת, או ``""`` כשהערך אינו ``hex`` כלל.

    **הנורמליזציה היא כל העניין, לא קוסמטיקה.** ``#FFFFCC``, ``#ffffcc``
    ו-``#FFC`` הם אותו צבע בדיוק על המסך, ובלי התכנסות לצורה אחת הם
    שלושה ערכים שונים במסד — כלומר סינון לפי צבע מחזיר שליש מהפתקים,
    בלי שגיאה ובלי סימן. שלוש ההמרות:

    * אותיות קטנות.
    * ``#rgb`` / ``#rgba`` מורחבים לכפילת כל ספרה, כמו שהדפדפן עושה.
    * ``alpha`` אטום (``ff``) בסוף נחתך — ``#ffffbaff`` הוא ``#ffffba``.

    **חמש ושבע ספרות נשארות כמות שהן** (בלי אותיות גדולות): הן אינן צורת
    ``hex`` חוקית ב-CSS ולכן הדפדפן מתעלם מהן ממילא, אבל הרג'קס שקדם
    לכאן קיבל אותן — ודחייה שלהן כאן הייתה מוחקת ערך קיים במסד במקום
    להשאירו ``legacy``.

    **רק מחרוזת היא ``hex``.** גוף JSON יכול לשאת מספר, רשימה או ``None``,
    ו-``.strip()`` על כל אחד מהם זורק — כלומר 500 במקום 400, לפני
    שהוולידציה הספיקה לומר מה לא תקין.
    """
    if not isinstance(value, str):
        return ""
    raw = value.strip()
    if not _HEX_COLOR_RE.match(raw):
        return ""
    digits = raw[1:].lower()
    if len(digits) in (3, 4):
        digits = "".join(ch * 2 for ch in digits)
    if len(digits) == 8 and digits.endswith("ff"):
        digits = digits[:6]
    return "#" + digits


#: ``hex`` מנורמל ← מזהה בפלטה. נבנה **פעם אחת** מ-:data:`NOTE_COLORS`,
#: כדי שהגוון הקנוני והגוונים ההיסטוריים יגיעו שניהם מאותה שורה. טבלה
#: שנכתבת ביד לצד הפלטה היא בדיוק המקום שבו שתיהן נסחפות.
_HEX_TO_COLOR_ID: Dict[str, str] = {}
for _color_id, _color_spec in NOTE_COLORS.items():
    for _variant in (_color_spec["hex"],) + tuple(_color_spec.get("legacy") or ()):
        _normalized = normalize_color_hex(_variant)
        if _normalized:
            _HEX_TO_COLOR_ID[_normalized] = _color_id
del _color_id, _color_spec, _variant, _normalized


def resolve_note_color(value: Any, *, default: Optional[str] = DEFAULT_NOTE_COLOR_ID) -> str:
    """**הצורה שנשמרת במסד** — מזהה פלטה, או ``hex`` legacy מנורמל.

    זו הפונקציה היחידה שמחליטה מה נכתב לשדה ``color``, וכל שלושת
    הכותבים עוברים דרכה. הקלט סובלני בכוונה — מזהה מהפלטה **או** ``hex``
    חופשי — כי סוכן דרך ה-MCP כותב ``hex``, בעוד שהבורר בממשק כותב מזהה,
    ושניהם צריכים להגיע לאותה צורה מאוחסנת.

    סדר ההכרעה:

    1. מזהה שקיים בפלטה ← נשמר כמות שהוא.
    2. ``hex`` שמתנרמל לגוון של הפלטה (קנוני **או** ``legacy``) ← נשמר
       כמזהה שלו. זה מה שהופך את ``#FFFFCC`` של פתק ישן ל-``yellow``
       בלי סקריפט.
    3. ``hex`` אחר ← נשמר כמות שהוא, מנורמל. הוא ``legacy``, והוא לא
       נמחק ולא מוחלף בכוח.
    4. כל השאר ← ``default``.

    ``default=None`` מחזיר ``""`` — "לא הצלחתי לפענח". **מה עושים עם
    התשובה הזו הוא החלטה של הקורא, לא של הפונקציה**, ושני הקוראים
    מחליטים אחרת בכוונה:

    * ``mcp_server/handlers`` **דוחה** בשגיאה עם רשימת המזהים התקינים.
      סוכן שמקבל ``ok`` על צבע שלא הוחל מדווח למשתמש דבר לא נכון, והוא
      גם היחיד שיכול לתקן בניסיון הבא אם אומרים לו מה חוקי.
    * ``webapp/sticky_notes_api`` **שומט** בעדכון. הבורר שם שולח רק
      מזהים שעברו בדיקה מול הפלטה בצד הלקוח, ולכן ערך פסול אינו קלט
      משתמש אלא באג בקוד שלנו — ודריסת הצבע הקיים בברירת מחדל הייתה
      הופכת אותו לאובדן נתונים במקום ל-no-op.
    """
    if isinstance(value, str):
        candidate = value.strip().lower()
        if candidate in NOTE_COLORS:
            return candidate
        as_hex = normalize_color_hex(value)
        if as_hex:
            return _HEX_TO_COLOR_ID.get(as_hex, as_hex)
    return default or ""


def note_color_id(stored: Any) -> str:
    """המזהה בפלטה של ערך מאוחסן, או ``""`` לצבע ``legacy``.

    זה מה שהבורר בממשק מסמן, וזה מה שסינון לפי צבע ישווה אליו. ``""``
    אינו כשל — הוא התשובה הנכונה לפתק שצבעו אינו בפלטה.
    """
    if not isinstance(stored, str):
        return ""
    candidate = stored.strip().lower()
    if candidate in NOTE_COLORS:
        return candidate
    return _HEX_TO_COLOR_ID.get(normalize_color_hex(stored), "")


def _color_hex_spellings(hex_value: Any) -> Tuple[str, ...]:
    """כל צורות הכתיבה של ``hex`` אחד, **בלי הבדלי רישיות**.

    ‏:func:`normalize_color_hex` מקפלת ארבע צורות לאותו צבע, וזו הפונקציה
    שהופכת את הקיפול הזה לכיוון ההפוך — מהצורה הקנונית אל כל מה שיכול
    לשבת במסד ולהתנרמל אליה. הרישיות **אינה** מטופלת כאן אלא בדגל ``i``
    של הרג'קס שנבנה ממנה, ולכן ``ffffcc`` לבדו מייצג גם ``FFFFCC`` וגם
    ``FfFfCc``.

    ארבע הצורות, כל אחת כנגד שורה ב-:func:`normalize_color_hex`:

    * שש ספרות — הצורה הקנונית עצמה.
    * שלוש ספרות — **רק כשכל זוג כפול**; ``#dbffe3`` אינו ניתן לקיצור.
    * שמונה ספרות עם ``alpha`` אטום — הסיומת ``ff`` נחתכת שם.
    * ארבע ספרות — קיצור של השמונה, ולכן קיים רק כששש הספרות ניתנות
      לקיצור.
    """
    canonical = normalize_color_hex(hex_value)
    if not canonical:
        return ()
    digits = canonical[1:]
    if len(digits) != 6:
        # חמש או שבע ספרות — ``normalize_color_hex`` משאירה אותן כמות שהן,
        # ואין להן צורת קיצור או ``alpha``.
        return (digits,)
    spellings = [digits, digits + "ff"]
    if all(digits[i] == digits[i + 1] for i in (0, 2, 4)):
        short = digits[0] + digits[2] + digits[4]
        spellings += [short, short + "f"]
    return tuple(spellings)


#: מזהה פלטה ← רג'קס **מעוגן וחסר-רישיות** שתופס כל צורה שבה הצבע הזה
#: יכול לשבת בשדה ``color``.
#:
#: **למה רג'קס ולא רשימת כתיבים.** רשימה הייתה צריכה למנות את ``#ffffcc``,
#: ‏``#FFFFCC``, ``#FfFfCc`` וכל 62 שאר הצירופים של שש ספרות — כלומר או
#: רשימה שאי אפשר לכתוב, או רשימה חלקית שמפספסת בשקט. דגל ``i`` אחד עושה
#: את כל העבודה הזו, והעיגון (``^``/``$``) מונע ממנו לתפוס ערך שהצבע הזה
#: הוא רק חלק ממנו.
#:
#: נבנה פעם אחת מ-:data:`NOTE_COLORS`, כולל ``legacy``, מאותה סיבה
#: ש-:data:`_HEX_TO_COLOR_ID` נבנה ממנה: טבלה שנייה שנכתבת ביד היא טבלה
#: שתיסחף.
NOTE_COLOR_PATTERNS: Dict[str, "re.Pattern[str]"] = {}
for _color_id, _color_spec in NOTE_COLORS.items():
    _alternatives: List[str] = []
    for _variant in (_color_spec["hex"],) + tuple(_color_spec.get("legacy") or ()):
        for _spelling in _color_hex_spellings(_variant):
            if _spelling not in _alternatives:
                _alternatives.append(_spelling)
    if _alternatives:
        # החלופות נכנסות לרג'קס בלי בריחה, וזה בטוח בדיוק בגלל
        # :data:`_HEX_COLOR_RE`: כל מה ש-:func:`normalize_color_hex` מחזירה
        # עבר דרכו, ולכן הוא ספרות הקסדצימליות בלבד — אין בו תו שמשמעותו
        # ברג'קס. הכניסה היא ``NOTE_COLORS``, כלומר ערכים שלנו ולא קלט
        # חיצוני; ערך חיצוני לעולם אינו מגיע לכאן, אלא נבדק מול הפלטה
        # ב-:func:`note_color_query`.
        NOTE_COLOR_PATTERNS[_color_id] = re.compile(
            "^#(" + "|".join(_alternatives) + ")$", re.IGNORECASE
        )
del _color_id, _color_spec, _alternatives, _variant, _spelling


def note_color_query(color_id: Any) -> Dict[str, Any]:
    """הפרדיקט שמוצא פתקים בצבע פלטה אחד — **בכל צורה שהוא שמור בה**.

    ‏``{"color": {"$in": [<המזהה>, <רג'קס>]}}``: המזהה תופס את מה שנכתב
    אחרי המעבר לפלטה, והרג'קס את ה-``hex`` ההיסטורי.

    **למה שני האיברים, ולא רק המזהה.** כל הכותבים עוברים היום דרך
    :func:`resolve_note_color` וכותבים מזהה, ו-``scripts/migrate_note_colors``
    מיישר את מה שכבר קיים — כלומר אחרי מיגרציה שרצה, האיבר השני מיותר.
    הוא כאן כי **נכונות שתלויה בכך שמישהו זכר להריץ סקריפט אינה נכונות**:
    עד שהיא רצה בכל סביבה, סינון על ``yellow`` לבדו היה מחזיר אפס פתקים
    במסד שבו 176 מהם שמורים כ-``#FFFFCC``. זו נקודת הסרה **אחת**: כשכל
    הסביבות מיושרות ומאומתות, מוחקים כאן את הרג'קס ואין מקום שני לתקן.

    ``$in`` ולא ``$or``: מונגו מתיר רג'קס כערך בתוך ``$in``, ואינו מתיר שם
    ביטוי ``$regex`` — "You cannot use ``$regex`` operator expressions inside
    an ``$in``" (``reference/operator/query/in``). לכן האיבר הוא אובייקט
    רג'קס מהודר, שנוסע כטיפוס BSON regex.

    ``ValueError`` על מזהה שאינו בפלטה, ולא פילטר ריק: פילטר שמתעלם
    ממסנן שנשלח משיב תשובה לשאלה אחרת מזו שנשאלה. הקורא הוא שמחליט אם
    זה 400 למשתמש או באג אצלו.
    """
    candidate = str(color_id or "").strip().lower()
    pattern = NOTE_COLOR_PATTERNS.get(candidate)
    if pattern is None:
        raise ValueError(f"note_color_query: unknown color id {color_id!r}")
    return {"color": {"$in": [candidate, pattern]}}


def note_color_hex(stored: Any) -> str:
    """ה-``hex`` שמוצג בפועל — **נגזר, ולעולם לא מאוחסן לצידו**.

    שני שדות שחייבים להישאר מסונכרנים הם שני שדות שיסטו; לכן במסמך יש
    ערך אחד, וזו הפונקציה שגוזרת ממנו את מה שהדפדפן צובע. פתק ``legacy``
    מחזיר את ה-``hex`` של עצמו, ולכן ממשיך להיראות בדיוק כפי שנראה.

    ערך שאינו ניתן לפענוח כלל מחזיר את גוון ברירת המחדל ולא ``""``:
    הצרכן היחיד הוא ``style.backgroundColor``, ומחרוזת ריקה שם משאירה
    פתק שקוף על רקע העמוד — כלומר טקסט על גבי קוד.
    """
    # **דרך ``note_color_id`` ולא במקביל לה.** הגרסה הראשונה בדקה כאן
    # "האם זה מזהה?" ואם לא — החזירה את ה-``hex`` כמות שהוא. התוצאה:
    # ``#FFFFCC`` קיבל ``id="yellow_light"`` אבל ``hex="#ffffcc"``, כלומר
    # הבורר סימן "צהוב" על פתק בגוון שאינו הצהוב של הפלטה. שני חלקים
    # שחולקים על אותה שאלה — נתפס בבדיקה, לא בעין.
    palette_id = note_color_id(stored)
    if palette_id:
        return str(NOTE_COLORS[palette_id]["hex"])
    as_hex = normalize_color_hex(stored)
    if as_hex:
        return as_hex
    return str(NOTE_COLORS[DEFAULT_NOTE_COLOR_ID]["hex"])
