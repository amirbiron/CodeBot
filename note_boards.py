"""
Note Boards — לוחות פתקים, ולוח ברירת המחדל שאי אפשר לאבד.

לוח הוא משטח שעליו יושבים פתקים שאינם שייכים לשום קובץ. המודול הזה מחזיק את
המנגנון של לוח ברירת המחדל ואת ריפוי הפתקים היתומים, ומקבל ``db`` כפרמטר —
בדיוק כמו ``sticky_notes_scope.sync_sticky_notes_on_rename`` — כדי שיהיה
ניתן לבדיקה מול stub בלי להרים אפליקציה.

**במה זה נבדל מ"שולחן עבודה" באוספים, ולמה במכוון.** ב-``collections_manager``
אין שדה ``is_default`` בכלל: הזיהוי הוא השוואת המחרוזת ``"שולחן עבודה"``
בשישה קבצים, אין שום חסימת מחיקה, וכשהאוסף נמחק נוצר בטעינה הבאה אוסף
**חדש וריק**. באוספים זה נסבל, כי הקבצים עצמם חיים ב-``code_snippets``
ושורדים — מוחקים אוסף ומאבדים את הסידור, לא את התוכן.

בלוח זה לא נסבל: הלוח **הוא** המקום היחיד של הפתק. לוח ברירת מחדל שנמחק
והוחלף בלוח חדש וריק היה משאיר את הפתקים במסד עם ``board_id`` שמצביע ללוח
מת — בלתי נראים בממשק ובלתי ניתנים לשחזור בלי גישה ישירה למונגו. ובנוסף,
זיהוי לפי שם נשבר ברגע שהמשתמש משנה את שם הלוח, וזה מותר במפורש.

לכן: ``is_default`` אמיתי, אינדקס ייחודי שמונע שני לוחות ברירת מחדל, וריפוי
שמתקן את ה**קישור** של פתק יתום במקום לייצר לוח פנטום.
"""
from __future__ import annotations

import logging
import unicodedata
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple

from webapp.file_name_display import has_hebrew

logger = logging.getLogger(__name__)

#: שם לוח ברירת המחדל. ניתן לשינוי על ידי המשתמש — הזיהוי הוא ``is_default``
#: ולא השם, ולכן שינוי שם אינו שובר כלום.
DEFAULT_BOARD_NAME = "לוח עבודה"

#: אורך מרבי לשם לוח.
MAX_BOARD_NAME = 120

#: תקרת לוחות למשתמש. האפיון אומר "ללא הגבלת מספר", והכוונה היא שהמשתמש לא
#: ייתקל בתקרה בשימוש רגיל — לא שאין תקרה בכלל. בלי שום גבול, באג בלקוח
#: שיוצר לוח בלולאה ימלא את האוסף בשקט.
#:
#: **כאן ולא ב-``webapp/note_boards_api``** (דצמבר 2026): גם הגיבוי האישי (``services/personal_backup_service``)
#: אוכף אותה בשחזור ומייצא עד אליה, והוא אינו אמור לייבא מודול של Flask בשביל מספר — ועד אז הוא גם החזיק עותק
#: מוקלד שלו (``BOARDS_EXPORT_LIMIT = 500``).
MAX_BOARDS_PER_USER = 500


def _boards_coll(db: Any):
    return getattr(db, "note_boards", None)


def _notes_coll(db: Any):
    return getattr(db, "sticky_notes", None)


def normalize_board_name(value: Any) -> str:
    """שם לוח מנורמל. ריק ⇒ שם ברירת המחדל, כדי שלא ייווצר לוח בלי שם."""
    name = " ".join(str(value or "").split())[:MAX_BOARD_NAME]
    return name or DEFAULT_BOARD_NAME


def ensure_default_board(db: Any, user_id: int) -> Optional[str]:
    """מזהה לוח ברירת המחדל של המשתמש, ויוצר אותו אם אינו קיים.

    אידמפוטנטית. מחזירה את מזהה הלוח כמחרוזת, או ``None`` אם אין אוסף.

    **על המרוץ:** שתי בקשות מקבילות של אותו משתמש יכולות שתיהן לגלות שאין
    לוח ולנסות ליצור. הגנת הקוד לבדה אינה מספיקה כאן, ולכן האינדקס
    ``one_default_per_user`` הוא ייחודי-חלקי (``is_default: True``) והמסד
    דוחה את השני. הכשל הזה צפוי ולא חריג, ולכן אחריו קוראים שוב — ומחזירים
    את הלוח שהמנצח יצר.
    """
    coll = _boards_coll(db)
    if coll is None:
        return None
    uid = int(user_id)

    existing = coll.find_one({"user_id": uid, "is_default": True})
    if existing:
        return str(existing.get("_id") or "") or None

    now = datetime.now(timezone.utc)
    doc: Dict[str, Any] = {
        "user_id": uid,
        "name": DEFAULT_BOARD_NAME,
        "is_default": True,
        "order": 0,
        "created_at": now,
        "updated_at": now,
    }
    try:
        coll.insert_one(doc)
    except Exception as exc:
        # מרוץ, או כל כשל אחר — לא מסיקים דבר מהחריגה עצמה.
        logger.info("default board insert did not complete: %s", exc)

    # אימות בקריאה חוזרת, ולא הסתמכות על ערך ההחזרה של הכתיבה: ``insert_one``
    # שהחזיר ``inserted_id`` אינו מוכיח שהמסמך נמצא, והמרוץ מייצר בדיוק את
    # המצב שבו הכתיבה שלנו נדחתה אבל הלוח כן קיים.
    confirmed = coll.find_one({"user_id": uid, "is_default": True})
    if not confirmed:
        logger.warning("default board missing after ensure", extra={"user_id": uid})
        return None
    return str(confirmed.get("_id") or "") or None


def board_order(doc: Dict[str, Any]) -> int:
    """``order`` של מסמך לוח כמספר שלם — סדר היצירה, שבמיון (:func:`_board_sort_key`) שובר שוויון בין לוחות
    באותו שם.

    **כל מי שקורא את השדה ממסמך במסד עובר כאן**: המיון, התשובה של ``webapp/note_boards_api`` (``_board_response``)
    והמקסימום שממנו נגזר ``order`` של לוח חדש (``create_board``), והייצוא והשחזור ב-
    ``services/personal_backup_service``. ההמרה הייתה כתובה בכל אחד מהם בנפרד, ובחלק מהם כ-``int(...)`` חשוף.

    הכותבים כותבים תמיד מספר שלם (:func:`ensure_default_board`, ``create_board``, ו-``_restore_note_boards`` בשחזור),
    ולכן ערך אחר מגיע רק מעריכה ביד במסד. ערך כזה — מחרוזת שאינה מספר, NaN, אינסוף, רשימה — הוא ``0``, ולא
    חריגה: ``int`` זורק עליו ``ValueError``, ``OverflowError`` או ``TypeError``, ועד היום החריגה הזו הפילה את
    רשימת הלוחות כולה, וב-``/boards`` זה 500 בלי אף לוח, גם כשרק מסמך אחד פגום.
    """
    try:
        return int(doc.get("order") or 0)
    except (TypeError, ValueError, OverflowError):
        # בלי לוג, בכוונה: הפונקציה רצה על כל לוח בכל טעינה של הרשימה, ולוג היה חוזר בכל טעינה עד שמישהו מתקן
        # את המסמך ביד. ו-0 אינו מאבד דבר: התפקיד היחיד של השדה הוא סדר בין לוחות באותו שם, ולוח עם 0 פשוט
        # מוצג ראשון ביניהם.
        return 0


#: אות סופית ← אותה אות בצורתה הרגילה. בסדר הא'-ב' ‏ך היא כ', ‏ם היא מ' וכן הלאה; בטבלת יוניקוד כל
#: סופית היא תו נפרד שיושב **לפני** הצורה הרגילה שלה (‏ך U+05DA, ‏כ U+05DB). בלי ההמרה ההשוואה נעצרת
#: על הסופית ולא ממשיכה לתו שאחריה: "אםב" היה קודם ל"אמא", כשלפי הא'-ב' ההכרעה היא בין ה-ב' לבין ה-א'.
_HEBREW_FINAL_TO_REGULAR = str.maketrans("ךםןףץ", "כמנפצ")


def _board_sort_key(doc: Dict[str, Any]) -> Tuple[Any, ...]:
    """מפתח המיון של לוח ב-:func:`list_boards` — הסדר שבו הלוחות מוצגים בכל מקום שקורא לה.

    1. **לוח ברירת המחדל ראשון** (``is_default``), תמיד — הוא הלוח הראשי: היחיד שאי אפשר למחוק, והיעד של
       הפתקים מלוח שנמחק (שניהם ב-``webapp/note_boards_api.delete_board``).
    2. **הקבוצה, לפי האות הראשונה בשם**: עברית (:func:`webapp.file_name_display.has_hebrew`), אחריה כל
       אות אחרת, ובסוף שם שאין בו אות בכלל. "אות" היא מה ש-``str.isalpha`` מקבל — הקטגוריות ``Lm``,
       ``Lt``, ``Lu``, ``Ll`` ו-``Lo`` ביוניקוד (התיעוד של ``str.isalpha`` ב-Python 3.11) — ולכן אימוג'י,
       ספרה או סימן בתחילת השם אינם נספרים: "📌 משימות" שייך לעברית, וממוין לפי ה-מ'. ומספיקה אות עברית
       אחת בהתחלה: ``מCLAUDE.md`` שייך לעברית גם כשכל השאר באנגלית.
    3. **השם, מהאות הראשונה והלאה, בהשוואה בסיסית**: בלי הבדל בין אותיות גדולות לקטנות, בלי ניקוד
       ואקסנטים (פירוק ``NFKD`` והשמטת תווי צירוף, קטגוריה ``M``), ואות סופית כמו הרגילה
       (:data:`_HEBREW_FINAL_TO_REGULAR`). בלי ``casefold`` כל האותיות הגדולות היו קודמות לקטנות,
       ו-``amir`` היה נופל אחרי ``To CC``.
    4. **שוברי שוויון**: השם המלא כפי שהוא, אחריו ``order`` (סדר היצירה, דרך :func:`board_order`), ואחריו
       המזהה — כך שגם שני לוחות באותו שם בדיוק מוצגים תמיד באותו סדר.

    הקירוב של שלב 3 — ‏NFKD, השמטת ``M`` ו-``casefold`` — הוא אותו קירוב שעושה ``_match_key`` ב-
    ``services/docs_index_service.py``, אבל **בכוונה אינו נשען עליו**: שם הבעלים הוא הדפדפן (מה ש-Chromium
    משווה כשהוא קופץ לטקסט בעמוד), וכל התאמה שלו לדפדפן הייתה משנה כאן את סדר הלוחות.
    """
    name = str(doc.get("name") or "")
    first_letter = next((index for index, char in enumerate(name) if char.isalpha()), None)
    if first_letter is None:
        group, text = 2, name
    else:
        group, text = (0 if has_hebrew(name[first_letter]) else 1), name[first_letter:]
    decomposed = unicodedata.normalize("NFKD", text)
    base = "".join(char for char in decomposed if not unicodedata.category(char).startswith("M"))
    primary = base.casefold().translate(_HEBREW_FINAL_TO_REGULAR)
    return (
        0 if doc.get("is_default") else 1,
        group,
        primary,
        name,
        board_order(doc),
        str(doc.get("_id") or ""),
    )


def list_boards(db: Any, user_id: int) -> List[Dict[str, Any]]:
    """לוחות המשתמש בסדר התצוגה — :func:`_board_sort_key`: ברירת המחדל ראשונה, ואחריה לפי השם."""
    coll = _boards_coll(db)
    if coll is None:
        return []
    cursor = coll.find({"user_id": int(user_id)})
    docs = [d for d in (list(cursor) if cursor is not None else []) if isinstance(d, dict)]
    docs.sort(key=_board_sort_key)
    return docs


def board_names_by_id(coll: Any, user_id: int, board_ids: Iterable[Any]) -> Dict[str, str]:
    """שמות הלוחות של המשתמש לפי מזהה — שאילתה אחת לכל המזהים, בהיטלה של השם בלבד.

    בשביל מי שמציג פתקים מכמה לוחות ורוצה לכתוב ליד כל אחד באיזה לוח הוא יושב: כרטיס
    "פתקים אחרונים" בדשבורד (``webapp/app._build_notes_snapshot``) ושורת התגובות שממתינות
    לסוכן בפריימר של ה-MCP (``ProductionBackend.pending_note_threads``). עד נובמבר 2026
    השליפה הייתה כתובה בתוך הפריימר, והדשבורד לא הכיר שמות לוחות בכלל.

    * ``coll`` הוא אוסף ``note_boards`` עצמו, ולא ``db``: לשני הקוראים יש גישה אחרת למסד.
    * המפתח הוא המזהה כמחרוזת, כמו ``board_id`` בפתק. לוח שאינו של ``user_id``, או שאינו
      קיים, חסר במפה, ושם ריק נשאר מחרוזת ריקה — הקורא מחליט מה מציגים במקומו.
    * מזהה שאינו ``ObjectId`` מדולג. על מחרוזת, ``ObjectId`` זורק רק ``InvalidId`` (נבדק
      במקור של pymongo 4.15.3, ``bson/objectid.py``, ``__validate``), ולכן רק אותו תופסים
      כאן. כשאין אף מזהה תקין, אין שאילתה.
    * **כשל של המסד עולה לקורא** (``PyMongoError``) ואינו נבלע כאן: מפה ריקה הייתה נראית
      בדיוק כמו "אין לוחות כאלה", וכל קורא רושם את הכשל בלוג שלו.
    """
    from bson import ObjectId  # lazy heavy import
    from bson.errors import InvalidId

    oids: List[Any] = []
    seen = set()
    for raw in board_ids or ():
        text = str(raw or "")
        if not text or text in seen:
            continue
        seen.add(text)
        try:
            oids.append(ObjectId(text))
        except InvalidId:
            continue
    if not oids:
        return {}
    names: Dict[str, str] = {}
    for board in coll.find({"_id": {"$in": oids}, "user_id": int(user_id)}, {"name": 1}):
        names[str(board.get("_id"))] = str(board.get("name") or "")
    return names


def reattach_orphan_notes(db: Any, user_id: int, known_board_ids: List[str], default_board_id: str) -> int:
    """מחזיר פתקים שמצביעים ללוח שאינו קיים אל לוח ברירת המחדל.

    מחזירה כמה פתקים אכן הועברו — נספר ב**קריאה חוזרת** ולא מ-
    ``modified_count``, שמדווח בחסר כשמסמך כבר היה בערך היעד.

    זהו ריפוי-עצמי מהסוג הנכון: הוא מתקן את הקישור של פתק קיים. ההפך
    מ-``collections_api``, שבמצב מקביל יוצר אוסף חדש וריק ומשאיר את הפריטים
    הישנים מאחור.
    """
    coll = _notes_coll(db)
    if coll is None or not default_board_id:
        return 0
    uid = int(user_id)
    # היעד עצמו חייב להיחשב תקין, אחרת פתק שכבר יושב על לוח ברירת
    # המחדל ייספר כיתום — וה-update_many "יעביר" אותו לאותו מקום,
    # כך שהספירה החוזרת לעולם לא תרד לאפס והדיווח יהיה שגוי.
    valid = [str(b) for b in (known_board_ids or []) if str(b)]
    if str(default_board_id) not in valid:
        valid.append(str(default_board_id))
    orphan_source = {"board_id": {"$nin": valid, "$exists": True, "$ne": None}}
    orphan_query = {"user_id": uid, **orphan_source}
    try:
        before = coll.count_documents(orphan_query)
    except Exception:
        return 0
    if not before:
        return 0
    # **דרך :func:`move_notes_to_board`, ולא ``update_many`` משלה** (דצמבר 2026): פתק יתום ששמו כבר תפוס
    # בלוח ברירת המחדל נדחה עד אז באינדקס הייחודי של השם, ה-``update_many`` נעצר עליו, והפתק — ולעיתים
    # גם הפתקים שאחריו — נשארו יתומים, וניסו שוב בכל טעינה של רשימת הלוחות. נמדד מול מונגו 8.0.4.
    # **רק כשל של המסד נבלע כאן:** זה ריפוי שרץ בתוך טעינת רשימת הלוחות, והרשימה עדיין נכונה בלעדיו;
    # ההפרש בספירה שמתחת אומר כמה באמת עברו. כל חריגה אחרת היא באג, ועולה (R10).
    from pymongo.errors import PyMongoError

    try:
        move_notes_to_board(db, uid, orphan_source, str(default_board_id))
    except PyMongoError:
        logger.warning("orphan notes reattach failed", exc_info=True)
    try:
        after = coll.count_documents(orphan_query)
    except Exception:
        return 0
    return max(0, before - after)


# ---------------------------------------------------------------------------
# העברת פתקים ללוח — המקום היחיד שכותב ``board_id`` של פתק קיים
# ---------------------------------------------------------------------------

#: כמה פעמים העברה של פתק אחד בוחרת שם מחדש, אחרי שהאינדקס הייחודי דחה את השם שנבחר — כלומר פתק
#: אחר תפס אותו בלוח היעד בין הקריאה לכתיבה. מרוץ כזה דורש כתיבה מקבילה לאותו לוח עם אותו שם,
#: ולכן ניסיון שני כמעט תמיד מספיק; התקרה רק מבטיחה שהלולאה נגמרת.
MOVE_TITLE_ATTEMPTS = 5

#: תקרת הסיומת (" (n)") שנבדקת לפני שמוותרים — לוח עם עשרת אלפים פתקים באותו שם אינו מצב שקורה,
#: אבל לולאה בלי גבול על נתון שאינו בשליטתנו היא לולאה בלי גבול.
MAX_TITLE_SUFFIX = 10_000


class BoardMoveTitleUnavailable(RuntimeError):
    """לא נמצא שם פנוי בלוח היעד — אחרי :data:`MOVE_TITLE_ATTEMPTS` ניסיונות, או מעבר ל-:data:`MAX_TITLE_SUFFIX`."""


class MovedNote(NamedTuple):
    """התוצאה של :func:`move_note_to_board`.

    ``doc`` — הפתק כמו שהכתיבה השאירה אותו (``ReturnDocument.AFTER``), או ``None`` כשהכתיבה המותנית
    לא תפסה כלום: הפתק כבר אינו במקור (נמחק, הועבר ממקום אחר, או אינו של המשתמש). ``None`` אינו
    הצלחה, והקורא מסווג אותו בקריאה חוזרת (K11). ``title`` — השם שנכתב: ``None`` כשהשם לא נכתב
    (פתק בלי שם), ``""`` כששם ריק נמחק, ואחרת השם — עם סיומת כשהשם היה תפוס בלוח היעד.
    ``suffixed`` — האם השם **קיבל סיומת** בהעברה. לא "השם שונה ממה שהקורא קרא": שם שהשתנה ממקום אחר בזמן
    ההעברה נכתב כמו שהוא (ראו :func:`move_note_to_board`), וההודעה למשתמש אינה צריכה לייחס אותו לסיומת.
    """

    doc: Optional[Dict[str, Any]]
    title: Optional[str]
    suffixed: bool = False


def _first_free_title(coll: Any, user_id: int, board_id: str, base: str) -> str:
    """השם הראשון מ-:func:`sticky_notes_target.title_candidates` שאינו תפוס בלוח ``board_id``.

    שאילתת ``$in`` אחת לכל :data:`sticky_notes_target.TITLE_SUFFIX_BATCH` מועמדים, על המפתחות של
    האינדקס הייחודי ``(user_id, board_id, title)`` ובהיטלה של השם בלבד — כך שבמצב הרגיל (השם פנוי, או
    תפוס פעם אחת) זו שאילתה אחת, ושום גוף של פתק אינו נקרא. **זו גם האכיפה כשהאינדקס לא אומת**
    (``_TITLE_INDEX_OK`` כבוי בוובאפ): השם שנבחר פנוי לפי המסד ברגע הקריאה. את המרוץ שאחרי הקריאה
    סוגר האינדקס, כשהוא קיים — :func:`move_note_to_board` מנסה שוב על ``DuplicateKeyError``.
    """
    from sticky_notes_target import TITLE_SUFFIX_BATCH, title_candidates

    first = 1
    while first <= MAX_TITLE_SUFFIX:
        candidates = title_candidates(base, first, TITLE_SUFFIX_BATCH)
        taken = {
            row.get("title")
            for row in coll.find(
                {"user_id": int(user_id), "board_id": str(board_id), "title": {"$in": candidates}},
                {"title": 1, "_id": 0},
            )
        }
        for candidate in candidates:
            if candidate not in taken:
                return candidate
        first += TITLE_SUFFIX_BATCH
    raise BoardMoveTitleUnavailable("no free title suffix")


def move_note_to_board(
    coll: Any,
    *,
    user_id: int,
    note_id: Any,
    source_filter: Dict[str, Any],
    target_board_id: str,
    stored_title: Any,
    placement: Optional[Dict[str, Any]] = None,
) -> MovedNote:
    """מעביר פתק אחד ללוח ``target_board_id`` — בכתיבה מותנית אחת, ועם שם פנוי בלוח היעד.

    **הפונקציה היחידה שמעבירה פתק קיים ללוח**, ושלושת המסלולים עוברים בה: ההעברה מהממשק (מלוח או
    מהארכיון, ``webapp/sticky_notes_api.move_note_to_board``), ובפתקים ששמם תפוס — גם מחיקת לוח
    והחזרת יתומים (:func:`move_notes_to_board`). עד דצמבר 2026 השניים האחרונים כתבו ``update_many``
    משלהם, בלי בדיקת שם, ונעצרו באינדקס הייחודי (נמדד מול מונגו 8.0.4).

    * ``coll`` — אוסף ``sticky_notes``. ``target_board_id`` — המזהה כמו שהוא נשמר בפתק, כלומר
      ``str`` של ה-``_id`` של לוח שהקורא כבר בדק שקיים ושייך למשתמש.
    * ``source_filter`` — **התנאי של הכתיבה**: איפה הפתק היה כשנקרא (``{"board_id": "<מקור>"}``,
      ``archived_notes_filter`` בלי ``user_id``, או התנאי של היתומים). הכתיבה תופסת רק פתק שעדיין שם,
      ולכן שתי העברות מקבילות של אותו פתק — רק אחת כותבת (U1). ``user_id`` מתווסף כאן תמיד.
    * ``stored_title`` — השם של הפתק כמו שנקרא. **שם תפוס בלוח היעד מקבל סיומת** "(2)", "(3)"...
      (:func:`sticky_notes_target.title_with_suffix`, הכרעת המשתמש), שנבחרת לפי מה שבלוח
      (:func:`_first_free_title`). כשהאינדקס בכל זאת דוחה — השם נתפס בין הקריאה לכתיבה — בוחרים שוב,
      עד :data:`MOVE_TITLE_ATTEMPTS` פעמים, ואז :class:`BoardMoveTitleUnavailable`. פתק בלי שם אינו
      יכול להתנגש, ולכן ``DuplicateKeyError`` שלו הוא באג ועולה כמו שהוא.
    * **הכתיבה מותנית גם בשם שנקרא** (``title`` שווה ל-``stored_title``, או חסר כשלא היה). השם נכתב
      בהעברה — לפעמים עם סיומת — ולכן שינוי שם בלשונית אחרת, בין הקריאה לכתיבה, היה נדרס בשם הישן; ו-
      ``updated_at`` לא זז בהעברה, כך ששום דבר לא היה מסמן שהשינוי אבד. כשהכתיבה לא תפסה, הפתק נקרא שוב **מהמקור**:
      אם הוא עדיין שם, השם שלו השתנה — ההעברה נבחרת מחדש מול השם העדכני; אם לא — ``doc`` הוא ``None``, והקורא מסווג.
    * ``placement`` — שדות מ-:data:`sticky_notes_target.BOARD_MOVE_PLACEMENT_FIELDS`, למיקום ולגודל
      של פתק חדש בלוח היעד. ``None`` — הפתק נשאר במקום ובגודל שלו.
    * **בלי** ``updated_at`` — :func:`sticky_notes_target.board_move_update`.

    כשל של המסד (``PyMongoError``) עולה לקורא: הפונקציה אינה מחליטה בשבילו אם הוא "אין".
    """
    from pymongo import ReturnDocument
    from pymongo.errors import DuplicateKeyError

    from sticky_notes_target import board_move_update, normalize_note_title

    uid = int(user_id)
    at_source = {**source_filter, "_id": note_id, "user_id": uid}
    for _attempt in range(MOVE_TITLE_ATTEMPTS):
        if stored_title is None:
            base, title_arg = "", None
            # שוויון ל-``None`` תופס גם שדה חסר וגם ``null`` — שניהם "אין שם" (כמו ``active_notes_filter``).
            title_condition: Dict[str, Any] = {"title": None}
        else:
            base = normalize_note_title(stored_title)
            # שם שהקנוניזציה מרוקנת (רווחים בלבד, טיפוס שאינו מחרוזת) נמחק — שם ריק אינו נשמר כ-``""``.
            title_arg = None if base else ""
            title_condition = {"title": stored_title}
        if base:
            title_arg = _first_free_title(coll, uid, target_board_id, base)
        update = board_move_update(board_id=target_board_id, title=title_arg, placement=placement)
        try:
            doc = coll.find_one_and_update(
                {**at_source, **title_condition}, update, return_document=ReturnDocument.AFTER
            )
        except DuplicateKeyError:
            if not base:
                raise
            # השם נתפס בלוח היעד בין הבחירה לכתיבה — בוחרים שוב, מול מה שבלוח עכשיו.
            continue
        if isinstance(doc, dict):
            return MovedNote(doc=doc, title=title_arg, suffixed=bool(base) and title_arg != base)
        # הכתיבה לא תפסה. הפתק עדיין במקור — כלומר השם שלו השתנה מאז שנקרא: בוחרים מחדש מול השם העדכני.
        # כבר לא במקור — ``None``, והקורא מסווג (K11).
        current = coll.find_one(at_source, {"title": 1})
        if not isinstance(current, dict):
            return MovedNote(doc=None, title=None)
        stored_title = current.get("title")
    raise BoardMoveTitleUnavailable("title kept changing or colliding")


def move_notes_to_board(db: Any, user_id: int, source_filter: Dict[str, Any], target_board_id: str) -> int:
    """מעביר ללוח ``target_board_id`` את כל הפתקים של המשתמש שעונים על ``source_filter`` — ושומר על שם
    אחד לכל לוח, באותו כלל של :func:`move_note_to_board`.

    שני קוראים: מחיקת לוח (``webapp/note_boards_api.delete_board`` — הפתקים עוברים ללוח ברירת המחדל)
    והחזרת יתומים (:func:`reattach_orphan_notes`). **בשניהם המיקום והגודל לא משתנים**, כמו עד היום:
    ההכרעה על מיקום של פתק חדש היא של ההעברה מהממשק.

    **העבודה פרופורציונלית להתנגשויות, ולא למספר הפתקים** (R8):

    1. פתקים בלי שם — ``update_many`` אחד. הם אינם יכולים להתנגש: האינדקס הייחודי מכיל רק פתקים
       שיש להם שם (:data:`sticky_notes_target.ONE_TITLE_PER_BOARD_INDEX`).
    2. **כל מה שנשאר במקור** — שאילתה אחת למזהים ולשמות (בלי גוף), ושאילתה אחת לשמות האלה בלוח היעד. כל שם
       פנוי — ופעם אחת בלבד, כי שני פתקים עם אותו שם יכולים להגיע משני לוחות יתומים — עובר
       ב-``update_many`` אחד, יחד עם פתק שהשם שלו נמחק בין שני השלבים: הקריאה אינה מסננת לפי שם, ולכן
       פתק כזה אינו נשאר מאחור. ה-``update_many`` הזה אינו כותב שם, ולכן שינוי שם מקביל אינו נדרס בו.
    3. השאר — ושם שנתפס בין הקריאה לכתיבה, שעליו ``update_many`` נעצר — עוברים אחד-אחד ב-
       :func:`move_note_to_board`, עם סיומת.

    מחזירה כמה פתקים לא עברו כי לא נמצא להם שם (:class:`BoardMoveTitleUnavailable`) — מצב שאין לו
    מסלול אמיתי. **הקורא מאמת בספירה חוזרת** של המקור, ולא סומך על ערך ההחזרה או על
    ``modified_count``: פתק שעבר בינתיים ממקום אחר אינו נספר כאן, וזה נכון.

    כשל של המסד (``PyMongoError``) עולה לקורא.
    """
    from pymongo.errors import DuplicateKeyError

    from sticky_notes_target import board_move_update, normalize_note_title

    coll = _notes_coll(db)
    if coll is None:
        raise RuntimeError("sticky_notes collection is unavailable")
    uid = int(user_id)
    target = str(target_board_id)
    scope = {**source_filter, "user_id": uid}

    coll.update_many({**scope, "title": {"$exists": False}}, board_move_update(board_id=target))

    remaining = [row for row in coll.find(scope, {"_id": 1, "title": 1}) if isinstance(row, dict)]
    if not remaining:
        return 0
    untitled_ids = [row["_id"] for row in remaining if "title" not in row]
    titled = [row for row in remaining if "title" in row]
    names = sorted({normalize_note_title(row.get("title")) for row in titled} - {""})
    taken = set()
    if names:
        taken = {
            row.get("title")
            for row in coll.find(
                {"user_id": uid, "board_id": target, "title": {"$in": names}}, {"title": 1, "_id": 0}
            )
        }
    free_ids: List[Any] = list(untitled_ids)
    rest: List[Dict[str, Any]] = []
    claimed = set()
    for row in titled:
        stored = row.get("title")
        name = normalize_note_title(stored)
        # רק שם שכבר נשמר בצורה הקנונית עובר בקבוצה: שם אחר נכתב מחדש, וזה תפקיד של המסלול האחד-אחד.
        if name and stored == name and name not in taken and name not in claimed:
            free_ids.append(row["_id"])
            claimed.add(name)
        else:
            rest.append(row)
    if free_ids:
        try:
            coll.update_many({**scope, "_id": {"$in": free_ids}}, board_move_update(board_id=target))
        except DuplicateKeyError:
            # שם נתפס בלוח היעד בין הקריאה לכתיבה. ``update_many`` נעצר על הפתק הזה, ומה שלא עבר —
            # נקרא שוב כאן, לפי המקור — עובר במסלול האחד-אחד, עם סיומת. זה מסלול צפוי, לא כשל.
            logger.info("board move: a title was taken during the bulk move; moving the rest one by one")
            rest.extend(
                row for row in coll.find({**scope, "_id": {"$in": free_ids}}, {"_id": 1, "title": 1})
                if isinstance(row, dict)
            )
    unmoved = 0
    for row in rest:
        try:
            move_note_to_board(
                coll,
                user_id=uid,
                note_id=row["_id"],
                source_filter=source_filter,
                target_board_id=target,
                stored_title=row.get("title"),
            )
        except BoardMoveTitleUnavailable:
            # הפתק נשאר במקור, והספירה החוזרת של הקורא רואה אותו. בלי השם בלוג — הוא תוכן של המשתמש.
            logger.warning("board move: no free title for note %s", row.get("_id"))
            unmoved += 1
    return unmoved
