"""שרשורי תגובות על פתקים — המודל והכללים, פעם אחת, לשני השירותים.

על פתק אפשר לפתוח שרשורי תגובות: המשתמש מגיב מהוובאפ, וכל סוכן מגיב דרך ה-MCP
(``codekeeper_comment_note``). כל שרשור הוא מסמך אחד באוסף :data:`NOTE_THREADS_COLLECTION`,
והתגובות יושבות בתוכו. מקור הדרישות: האפיון "שרשורי תגובות על פתקים" ב-Ck, וההחלטות
שבפתק שעליו (הפיצ'ר פתוח לכל המשתמשים; תשובה על שרשור שנפתר פותחת אותו כברירת מחדל,
ואפשר גם לענות בלי לפתוח).

**למה מודול משותף בשורש.** לאוסף יש שני כותבים: שירות ה-MCP, והוובאפ (ה-PR שאחרי זה).
כלל שכתוב פעמיים מתפצל — שדה נגזר שאחד הכותבים שוכח לעדכן הוא בדיוק
``derived-field-added-to-one-writer``. לכן **כל** בניית מסמך וכל שינוי של ``note_threads``
עוברים דרך הפונקציות כאן, ו-``tests/test_note_threads_single_writer.py`` סורק את הריפו
ונופל על כתיבה לאוסף מכל מקום אחר.

**טהור**, כמו ``sticky_notes_target`` ו-``mcp_uploads``: בלי Flask ובלי pymongo בזמן הייבוא,
ובלי שום תופעת לוואי בייבוא. פעולות על המסד מקבלות את האוסף בהזרקה, ו-``bson`` /
``pymongo`` נטענים בתוך הפונקציות שצריכות אותם.

**אטומיות.** כל שינוי של שרשור קיים הוא ``find_one_and_update`` אחד: התגובה נדחפת
(``$push``), ובאותה פעולה מתעדכנים ``last_author_kind``, ``last_at``, הסטטוס והמונים.
אין מצב ביניים שבו התגובה נכתבה והסטטוס עוד לא (``state-record-without-state-change``).
התנאים — התקרות, והסטטוס שהפעולה דורשת — יושבים **בפילטר** (CAS), ולכן שתי כתיבות
מקבילות אינן יכולות לעבור תקרה יחד (``race-toctou``). כשהפילטר לא תפס, קריאה חוזרת
מסווגת למה, וזו התשובה.

**עריכה ומחיקה של תגובה קיימת** (:func:`edit_comment`, :func:`delete_comment`) קוראות קודם
את התגובה עצמה, ורק אותה (היטלת ``$elemMatch``), ואז כותבות ב-CAS שנושא את **הגוף שנקרא**.
כך השינוי ב-``body_bytes`` מחושב מהגוף שבאמת היה במסד, ועריכה מקבילה שהחליפה אותו בינתיים
מכשילה את הפילטר במקום לשבש את המונה. מחיקה היא עדכון ב-pipeline אחד: התגובה יורדת — או,
כשהיא היחידה בשרשור, מוחלפת ב"התגובה נמחקה" (:func:`is_deleted_comment`) — ובאותה פעולה
המסד מחשב מחדש מהמערך שנשאר את ``comment_count``, ``deleted_count``, ``last_at`` ו-
``last_author_kind``. **עריכה אינה פעילות:** היא אינה נוגעת ב-``last_at``, ב-
``last_author_kind`` ובסטטוס, ולכן אינה מזיזה את סדר השרשורים ואינה משנה למי השרשור מחכה.

**גרסת השרשור** (``revision``, :func:`thread_revision`). כל כתיבה כאן — יצירה, תשובה, סגירה,
פתיחה מחדש, הסגירה שבהעברה לארכיון, עריכה ומחיקה — מעלה אותה באחת, **באותה פעולה** ובמקום אחד
(:func:`_revised`). כך מי שקרא שרשור בגרסה N ואחר כך כתב בו יודע מהגרסה שחזרה אם הכתיבה שלו הייתה
היחידה מאז: N+1 — כן; כל מספר אחר — מישהו כתב בינתיים, ומה שהוא מציג צריך להיקרא מחדש. מספר
התגובות אינו תשובה לשאלה הזו: עד שנוספו עריכה ומחיקה הרשימה רק גדלה, ושני מספרים שווים פירושם
אותה רשימה — אבל מחיקה ותשובה מקבילות משאירות את המספר כמו שהיה, ועריכה אינה משנה אותו בכלל.
מסמך שנכתב לפני שהשדה נוסף נקרא כאפס, ו-``$inc`` על שדה חסר כותב 1, כך שאין צורך במיגרציה.
``tests/test_note_threads_single_writer.py`` נופל על כתיבה במודול שאינה עוברת ב-:func:`_revised`.

**התחום הוא תמיד המשתמש, ובפעולה על פתק אחד — גם הפתק.** כל שאילתה כאן מסננת ``user_id``,
וכל מסמך שנכתב נושא אותו. כל מה שפועל על השרשורים של פתק אחד תחום ל-``user_id`` ול-``note_id``
יחד (:func:`thread_scope`): :func:`create_thread` והקריאה החוזרת אחריה, :func:`add_comment`,
:func:`resolve_thread`, :func:`reopen_thread`, :func:`edit_comment` ו-:func:`delete_comment`
(כולל הקריאה שמסווגת למה העדכון לא תפס),
:func:`resolve_open_threads`, :func:`list_threads`, :func:`load_comments`, :func:`load_thread` ו-:func:`delete_note_threads`. זה נכון גם כשיש
``_id`` של שרשור: מזהה שרשור של משתמש אחר, או של פתק אחר של אותו משתמש, הוא "לא נמצא".
**הקריאות שעוברות על כמה פתקים אינן תחומות לפתק אחד — בכוונה:**
:func:`open_thread_counts` סופרת בשאילתה אחת את השרשורים הפתוחים בפתקים שהקורא העביר
(``note_id`` מתוך הרשימה שלו), :func:`list_threads_for_notes` מחזירה בשאילתה אחת את תקצירי
השרשורים של הפתקים שהקורא העביר (הבועות ברשימת הפתקים בוובאפ), :func:`comments_by_ref`
שולפת תגובות לפי מזהה בשביל שולח הפוש, :func:`pending_for_agent` עוברת על כל הפתקים של
המשתמש, בשביל שורת הפריימר, ו-:func:`search_comments` מחפשת בתגובות של כל הפתקים של המשתמש,
בשביל החיפוש בפתקים.

**ההרשאה עצמה אינה כאן**, אלא אצל הקורא. בפעולה על פתק אחד היא נבדקת **לפני** הקריאה
לפונקציה כאן: הפתק שייך לקורא, ופתק ריפו פתוח רק לאדמין — ב-MCP זה השער המשותף של
``codekeeper_get_note`` ו-``codekeeper_comment_note`` (``mcp_server/handlers.py``). בשורת
הפריימר היא חלה על התוצאה: ``pending_note_threads`` (``mcp_server/backend.py``) משאירה מתוך
:func:`pending_for_agent` רק פתקים ש-``codekeeper_get_note`` היה מחזיר לקורא. ובחיפוש היא חלה
על התוצאה של :func:`search_comments`, לפני שאילתת הפתקים שעליה חלה התקרה:
``ProductionBackend.search_notes`` מוריד ממנה פתק ריפו למי שאינו אדמין. ``user_id``
מגיע תמיד מהזהות המאומתת של הקורא (ב-MCP — הטוקן), ולעולם לא מארגומנט שהלקוח שלח.

**גיבוי ושחזור.** הגיבוי האישי מייצא את שרשורי כל פתק יחד עם הפתק (:func:`threads_for_backup`,
:func:`thread_backup_record`), כל שרשור עם הזהות שלו (``backup_id``), והשחזור כותב אותם לפתק — שמקבל ``_id``
חדש — דרך :func:`restore_threads`, שבונה כל שרשור מחדש, מחשב את המונים שלו מהתגובות, ושומר את הזהות
כ-``restored_from``; על פתק שכבר היה בחשבון הוא משלים רק שרשורים שאינם עליו עדיין.

**"עצר ומחכה לך"** (:data:`BLOCKS_ON_USER_FIELD`, :func:`blocked_on_user`). סוכן יכול לסמן תגובה שלו כתגובה
שהעבודה שלו נעצרה עד שהמשתמש יענה. הסימון נשמר **על התגובה**, ועל השרשור נשמר שדה נגזר — האם התגובה האחרונה
מסומנת (:data:`LAST_BLOCKS_ON_USER_FIELD`) — שמחושב באותה פעולה של כל כתיבה שמשנה את התגובה האחרונה, בדיוק כמו
``last_author_kind``: יצירה, תשובה, סגירה עם משפט סיכום, מחיקה (מהתגובה שנשארה אחרונה) ושחזור מגיבוי. המצב
"עצר ומחכה לך" נגזר ממנו ומ-:func:`awaits_user`, ולכן אין מה לכבות: תשובה, סגירה, או מחיקה של התגובה המסומנת
מכבות אותו מעצמן.

**סימן השינוי של פתק** (:func:`threads_signal`, :func:`note_thread_signals`). סכום הגרסאות של כל השרשורים על
הפתק: כל כתיבה מעלה גרסה של שרשור אחד באחת (או של כמה, בסגירה שבהעברה לארכיון), שרשור חדש נכנס בגרסה 1,
ושרשור יורד רק עם הפתק שלו — ולכן הסכום **רק עולה**. הדגימה של הוובאפ נושאת אותו לכל פתק, ולפיו הדפדפן יודע
שהבועות שלו ישנות; ומכיוון שהוא רק עולה, הדפדפן יכול להשוות "חדש יותר ממה שיש לי" בלי לסמוך על הסדר שבו
התשובות חוזרות.

**מחיקת פתק.** מחיקת פתק בוובאפ היא מחיקה קשה (``delete_one``), ואין לפתקים סל מחזור.
:func:`delete_note_threads` מוחקת את שרשורי הפתק, וראוט המחיקה בוובאפ
(``webapp/sticky_notes_api.py:delete_note``) קורא לה **רק אחרי** שמחיקת הפתק עצמו הצליחה
(``deleted_count == 1``) — בסדר ההפוך, מחיקה שנכשלה הייתה מוחקת שרשורים של פתק שנשאר.
שרשור יתום עדיין אפשרי: כשמחיקת השרשורים נכשלת אחרי שהפתק נמחק, או כשסוכן מגיב בדיוק
ברגע שהפתק נמחק (הבדיקה שהפתק קיים קודמת לכתיבה). כל הקוראים כאן עמידים לו: הם מגיעים
לשרשורים דרך פתק קיים.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from file_dates import as_utc, parse_backup_time
from sticky_notes_target import NOTE_SEARCH_PREVIEW_CHARS, canonical_title_text, note_search_needle_error

__all__ = [
    "AGENT_CLIENT_LABELS",
    "AUTHOR_AGENT",
    "AUTHOR_USER",
    "BLOCKS_ON_USER_FIELD",
    "COMMENT_SNIPPET_CHARS",
    "COMMENT_SNIPPET_LEAD_CHARS",
    "MAX_CLIENT_NAME_CHARS",
    "MAX_COMMENTS_PER_THREAD",
    "MAX_COMMENT_CHARS",
    "MAX_THREAD_BODY_BYTES",
    "MAX_WORKING_ON_CHARS",
    "LAST_BLOCKS_ON_USER_FIELD",
    "NOTE_COMMENT_PUSH_KIND",
    "NOTE_THREADS_BY_NOTE_INDEX",
    "NOTE_THREADS_COLLECTION",
    "NOTE_THREADS_PENDING_INDEX",
    "NOTE_THREADS_RETIRED_INDEXES",
    "STATUS_OPEN",
    "STATUS_RESOLVED",
    "THREAD_SUMMARY_FIELDS",
    "UNKNOWN_AGENT_LABEL",
    "add_comment",
    "agent_author",
    "author_label",
    "awaits_user",
    "blocked_on_user",
    "blocks_on_user_error",
    "body_wire_bytes",
    "comment_body_error",
    "comment_search_pipeline",
    "comments_by_ref",
    "create_thread",
    "delete_comment",
    "delete_note_threads",
    "display_order",
    "edit_comment",
    "is_canonical_note_id",
    "is_deleted_comment",
    "list_threads",
    "list_threads_for_notes",
    "live_comment_count",
    "load_comments",
    "load_thread",
    "normalize_client_name",
    "note_comment_push_event",
    "note_thread_signals",
    "note_threads_indexes",
    "open_thread_counts",
    "parse_thread_id",
    "pending_for_agent",
    "reopen_thread",
    "resolve_open_threads",
    "resolve_thread",
    "restore_threads",
    "search_comments",
    "stored_comment",
    "thread_backup_record",
    "thread_revision",
    "thread_scope",
    "threads_for_backup",
    "threads_signal",
    "user_author",
    "utf8_encodable",
    "working_on_or_error",
]

logger = logging.getLogger(__name__)

NOTE_THREADS_COLLECTION = "note_threads"

#: תקרת אורך לתגובה, בתווים (נקודות קוד). המספר מהעיצוב — המונה "0 / 4,000" — ומההחלטה
#: שבפתק על האפיון, שהחליפה את ההצעה של אלפיים.
MAX_COMMENT_CHARS = 4_000

#: כמה תגובות שרשור אחד מחזיק. בלם ללולאה של סוכנים שעונים זה לזה: בלי תקרה, "שרשורים
#: קצרים" היא הבטחה ולא חוזה.
MAX_COMMENTS_PER_THREAD = 50

#: תקרת אורך ל-``working_on`` — "על מה הסוכן עבד", שורה אחת ליד שם הסוכן.
MAX_WORKING_ON_CHARS = 60

#: תקרת אורך לשם הלקוח שנשמר ליד תגובת סוכן — מה שהלקוח הצהיר בחיבור; השמות שנצפו
#: בייצור קצרים בהרבה (``claude-code``, ``Anthropic/ClaudeAI``, ``Gemini``). התקרה חוסמת
#: את גודל המטא-דאטה של תגובה, ש-:data:`MAX_THREAD_BODY_BYTES` נשען עליו. זו תווית ולא
#: תוכן, ולכן היא מקוצרת ולא נדחית — כמו ``anchor_text`` של פתק.
MAX_CLIENT_NAME_CHARS = 64

#: תקרה על **סך הגדלים** של גופי התגובות בשרשור, בבתים כפי שהם נשלחים ב-JSON
#: (:func:`body_wire_bytes`). נאכפת אטומית בפילטר מול המונה ``body_bytes`` שבמסמך.
#:
#: **למה תקרה שלישית, שאינה באפיון:** בלעדיה שרשור מלא — 50 תגובות של 4,000 תווים בעברית —
#: שוקל כ-400KB, יותר מתקציב תשובה של שרת ה-MCP (``OUTPUT_BYTE_BUDGET``), ושום קריאה לא
#: הייתה מחזירה אותו שלם: התגובות הראשונות היו נעלמות מכל סוכן. עם התקרה, שרשור אחד תמיד
#: נכנס בתשובה אחת, וזה מעוגן בטסט שבונה את השרשור הגרוע ביותר ומודד אותו כפי שהוא נשלח.
#: שרשור שהגיע לתקרה עונה ``thread_too_long``, וממשיכים בשרשור חדש על אותו פתק.
MAX_THREAD_BODY_BYTES = 160_000

#: כמה **תווים** מתגובה מוצגים בתוצאת חיפוש שנמצאה בשרשור (:func:`search_comments`).
#:
#: **אותו מספר של התצוגה המקדימה של גוף הפתק, ובכוונה** — הכרעת המשתמש (דצמבר 2026): הקטע
#: מהתגובה והתצוגה המקדימה של הגוף הם שני חלונות טקסט באותה תוצאה, ושני גדלים שונים היו
#: נראים כמו טעות. לכן זה הקבוע ההוא ולא מספר שמוקלד שוב: מי שמשנה את אורך התצוגה המקדימה
#: משנה את שניהם. תווים ולא בייטים, מאותה סיבה של התצוגה המקדימה (H6).
COMMENT_SNIPPET_CHARS = NOTE_SEARCH_PREVIEW_CHARS

#: כמה תווים לכל היותר מוצגים **לפני** ההתאמה, כדי שיהיה הקשר. כשההתאמה ארוכה, ההקשר מתקצר
#: קודם, כדי שההתאמה כולה תיכנס בקטע (ראו :func:`comment_search_pipeline`).
COMMENT_SNIPPET_LEAD_CHARS = 50

STATUS_OPEN = "open"
STATUS_RESOLVED = "resolved"
_STATUSES = (STATUS_OPEN, STATUS_RESOLVED)

AUTHOR_USER = "user"
AUTHOR_AGENT = "agent"
_AUTHOR_KINDS = (AUTHOR_USER, AUTHOR_AGENT)

#: שם הלקוח (מה שהלקוח מצהיר בחיבור — ``$mcp_client_name`` בלוח האנליטיקס) ← השם שמוצג.
#: הטבלה "מי כתב" שבאפיון. לקוח שאינו כאן מוצג בשמו כמו שהוא.
AGENT_CLIENT_LABELS: dict[str, str] = {
    "claude-code": "CC",
    "Anthropic/ClaudeAI": "Claude",
    "Gemini": "Gemini",
}

#: מה שמוצג לסוכן שהלקוח שלו לא נודע (החיבור לא נשא שם).
UNKNOWN_AGENT_LABEL = "סוכן"

#: ``kind`` של אירוע התראה על תגובת סוכן באוסף ``push_events``.
NOTE_COMMENT_PUSH_KIND = "note_comment"

#: האינדקס של השרשורים של פתק — ``(user_id, note_id, revision)``. **``revision`` במפתח בשביל סימן השינוי**
#: (:func:`note_thread_signals`): הדגימה של הוובאפ שואלת אותו לכל המשטח כל כמה שניות, ועם הגרסה במפתח היא נענית
#: מהאינדקס בלבד, בלי לקרוא אף מסמך שרשור (נמדד מול mongod 8.0.4: ``PROJECTION_COVERED`` מעל ``IXSCAN``,
#: ``totalDocsExamined`` 0). כל שאר הקוראים — השרשורים של פתק, הספירה, המחיקה עם הפתק והגיבוי — משתמשים בתחילית
#: ``(user_id, note_id)``, כמו באינדקס שהוא החליף (:data:`NOTE_THREADS_RETIRED_INDEXES`).
NOTE_THREADS_BY_NOTE_INDEX = "note_threads_user_note_rev_idx"
NOTE_THREADS_PENDING_INDEX = "note_threads_user_status_last_author_idx"

#: אינדקסים שהוחלפו, ולכן מופלים בעלייה — ``{שם ישן: השם שמחליף אותו}``.
#: ``DatabaseManager._create_note_threads_indexes`` מפיל אינדקס ישן **רק אחרי** שהאינדקס שמחליף אותו נמצא במצב
#: המבוקש, כך שבשום רגע האוסף אינו בלי אינדקס על ``(user_id, note_id)``. ``note_threads_user_note_idx`` —
#: ``(user_id, note_id)``, שהוא תחילית של :data:`NOTE_THREADS_BY_NOTE_INDEX`: בלי ההפלה הוא היה נשאר באשכול,
#: מתוחזק בכל כתיבה, ואף שאילתה לא הייתה צריכה אותו.
NOTE_THREADS_RETIRED_INDEXES: dict[str, str] = {"note_threads_user_note_idx": NOTE_THREADS_BY_NOTE_INDEX}

#: כמה פעמים פעולת CAS נשלחת שוב כשהקריאה החוזרת מראה שהמצב זז בין השתיים (סטטוס
#: שהתהפך באמצע). אחרי זה — ``conflict``.
_CAS_ATTEMPTS = 3

_HEX_ID_RE = re.compile(r"^[0-9a-fA-F]{24}$")

#: המפתחות של ``author`` (וגם של ``resolved_by``), בסדר שבו הם נשמרים.
_AUTHOR_FIELDS = ("kind", "client", "working_on")

#: שדות היעד של פתק שאירוע ההתראה נושא — ``note_target_ref`` של ``sticky_notes_target``.
_PUSH_TARGET_FIELDS = ("target", "file_name", "file_id", "board_id", "repo_name", "repo_path")

#: השדות של **תקציר** שרשור — מה שהבועות שמעל הפתק צריכות: המספר שבבועה (``comment_count``
#: פחות ``deleted_count``: "התגובה נמחקה" אינה נספרת בבועה), הסטטוס, "מחכה לך"
#: (``last_author_kind``), והסדר (``created_at``). בלי התגובות, ובלי ``body_bytes`` /
#: ``resolved_by`` שרק חלונית פתוחה צריכה. היטלת **הכללה** ולא החרגה: שדה שיתווסף למסמך
#: בעתיד לא ייגרר מעצמו לכל טעינת לוח (``work-disproportionate-to-answer`` §5).
#:
#: **ועוד שניים, בשביל "עצר ומחכה לך" ובשביל סימן השינוי:** ``last_blocks_on_user`` (:func:`blocked_on_user`), ו-
#: ``revision`` — ממנה נגזר סימן השינוי של הפתק (:func:`threads_signal`) שנשלח עם התקצירים, כדי שהדפדפן ישמור אותו
#: מאותה קריאה שממנה הבועות שלו. הגרסה עצמה אינה נשלחת בתקציר (``_thread_summary_out`` בוובאפ בונה מרשימה מפורשת).
THREAD_SUMMARY_FIELDS = ("note_id", "status", "comment_count", "deleted_count", "last_author_kind",
                         "last_blocks_on_user", "revision", "created_at")

#: השדה של גרסת השרשור — ראו בראש המודול, :func:`_revised` ו-:func:`thread_revision`.
_REVISION_FIELD = "revision"

#: **הסימון "עצר ומחכה לך" על תגובה** — ``True``, ורק על תגובה של סוכן שסימן אותה (``blocks_on_user`` של
#: ``codekeeper_comment_note``). תגובה שלא סומנה **אינה נושאת את השדה**, כמו ``edited_at`` של תגובה שלא נערכה.
BLOCKS_ON_USER_FIELD = "blocks_on_user"

#: **השדה הנגזר על השרשור: האם התגובה האחרונה בו מסומנת** (:data:`BLOCKS_ON_USER_FIELD`). כמו ``last_author_kind`` —
#: נכתב באותה פעולה של כל כתיבה שמשנה את התגובה האחרונה, ומחושב מחדש במחיקה ובשחזור. מסמך שנכתב לפני שהשדה נוסף
#: אינו נושא אותו, וזה "לא" — אז אף תגובה בו לא סומנה, ולכן אין מיגרציה.
LAST_BLOCKS_ON_USER_FIELD = "last_blocks_on_user"

#: מה שתשובה לעריכה או למחיקה של תגובה צריכה מהשרשור, **בלי** התגובות: המצב שהחלונית מציגה
#: (``_thread_state_out`` בוובאפ), המונים, והגרסה שהכתיבה השאירה. התגובה עצמה נוספת להיטלה
#: ב-``$elemMatch`` לפי המזהה (:func:`_one_comment_projection`), ולכן גם היא נקראת לבד, ולא השרשור כולו.
_COMMENT_CHANGE_FIELDS = ("status", "resolved_by", "resolved_at", "last_author_kind", LAST_BLOCKS_ON_USER_FIELD,
                          "last_at", "comment_count", "deleted_count", "body_bytes", _REVISION_FIELD)


# -- גדלים, מזהים וקלט ------------------------------------------------------


def utf8_encodable(text: str) -> bool:
    """האם המחרוזת ניתנת לקידוד UTF-8 — ``False`` על surrogate בודד, ש-BSON ו-JSON לא יישאו.

    **ציבורית, כי הכלל הזה נכתב פעם אחת** (R6 ב-amir-bug-patterns): גם כלי הקבצים של
    שרת ה-MCP שואלים אותו לפני שהם כותבים (``_not_utf8_text`` ב-``mcp_server/handlers.py``),
    ולא מחזיקים עותק משלהם.
    """
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def body_wire_bytes(body: str) -> int:
    """כמה בתים הגוף תופס בתשובת JSON — כולל המירכאות וה-escape-ים.

    ``json.dumps(..., ensure_ascii=False)`` בקידוד UTF-8 כותב מחרוזת בדיוק כמו
    ``pydantic_core.to_json`` שבו שרת ה-MCP מודד תשובה (``mcp_server.answer_size.wire_json``):
    אותם escape-ים לתווי בקרה, ל-``"`` ול-``\\``, ותווים שאינם ASCII כמו שהם. השוויון נמדד
    על כל נקודות הקוד שאינן surrogate, ומעוגן ב-``tests/test_note_threads.py``. המודול אינו
    מייבא את ``answer_size`` עצמו כי הוא חלק מ-``mcp_server``, והוובאפ אינו מייבא את החבילה הזו.
    """
    return len(json.dumps(body, ensure_ascii=False).encode("utf-8"))


def _hex_id(value: Any) -> str | None:
    """מזהה בצורת ``str(ObjectId)`` — 24 תווי hex באותיות קטנות — או ``None``."""
    text = value.strip() if isinstance(value, str) else ""
    if not _HEX_ID_RE.match(text):
        return None
    return text.lower()


def parse_thread_id(value: Any) -> str | None:
    """מזהה שרשור בצורתו הקנונית (24 תווי hex באותיות קטנות) — או ``None``.

    הערך מגיע מהלקוח, ולכן נבדק לפני כל המרה (``external-input-isinstance``). קטנות
    ולא גדולות: ``str(ObjectId)`` היא תמיד קטנה, וזו הצורה שכל קורא אחר יחפש.
    """
    return _hex_id(value)


def is_canonical_note_id(value: Any) -> bool:
    """האם ``value`` הוא ``note_id`` בצורה שבה הוא נשמר כאן: 24 תווי hex באותיות קטנות."""
    return isinstance(value, str) and bool(_HEX_ID_RE.match(value)) and value == value.lower()


def _canonical_note_id(note_id: Any) -> str:
    """``note_id`` כפי שהוא נשמר — ``ValueError`` על כל צורה אחרת.

    המזהה נשמר כמחרוזת hex קטנה, כמו ``sticky_note_versions.note_id`` ואירועי ההתראה.
    מזהה באותיות גדולות היה כותב שרשור שאף קריאה לא תמצא — ולכן כאן זו שגיאת תכנות
    שעולה, ולא תיקון שקט: הקוראים מעבירים את מה ש-``_clean_note_id`` החזיר.
    """
    if not is_canonical_note_id(note_id):
        raise ValueError("note_id must be the canonical lowercase 24-hex id")
    return note_id


def comment_body_error(body: Any) -> dict[str, Any] | None:
    """הסירוב לגוף תגובה — או ``None``, ואז הגוף נשמר **בדיוק כפי שנשלח**.

    אותו כלל של גוף פתק (``mcp_server/handlers._note_content_error``): בלי ניקוי; ריקנות
    נשפטת על עותק בלי רווחים בקצוות, והמקור הוא מה שנשמר; האורך נמדד על מה שנשמר.
    **סירוב ולא חיתוך** (``silent-truncation-at-sink``): סוכן אינו רואה את מה שנשמר, וחיתוך
    שקט הוא אובדן שהוא לעולם לא ילמד עליו.

    ``invalid_body`` גם למחרוזת שאי אפשר לקודד ב-UTF-8 (surrogate בודד): BSON לא יקבל אותה,
    ותשובת JSON לא תוכל לשאת אותה.
    """
    if not isinstance(body, str):
        return {"ok": False, "error": "invalid_body"}
    if not body.strip():
        return {"ok": False, "error": "empty_body"}
    if len(body) > MAX_COMMENT_CHARS:
        return {"ok": False, "error": "body_too_long", "max": MAX_COMMENT_CHARS}
    if not utf8_encodable(body):
        return {"ok": False, "error": "invalid_body"}
    return None


def working_on_or_error(value: Any) -> str | dict[str, Any]:
    """``working_on`` מנורמל לשורה אחת — או **מילון שגיאה** (הקורא מזהה ב-``isinstance``).

    "על מה הסוכן עבד" מגיע מהסוכן, ולכן נבדק כאן: חובה, ועד :data:`MAX_WORKING_ON_CHARS`
    תווים. הנרמול הוא של שם פתק (``canonical_title_text``): רווחים בקצוות יורדים ושורות
    מתכווצות לשורה אחת, כי זו תווית שיושבת בשורה אחת ליד שם הסוכן. האורך נמדד **אחרי**
    הנרמול, כי זה מה שנשמר ומוצג; ומעבר לתקרה — סירוב, לא חיתוך.
    """
    if value is None:
        return {"ok": False, "error": "working_on_required", "max": MAX_WORKING_ON_CHARS}
    if not isinstance(value, str) or not utf8_encodable(value):
        return {"ok": False, "error": "invalid_working_on"}
    text = canonical_title_text(value)
    if not text:
        return {"ok": False, "error": "working_on_required", "max": MAX_WORKING_ON_CHARS}
    if len(text) > MAX_WORKING_ON_CHARS:
        return {"ok": False, "error": "working_on_too_long", "max": MAX_WORKING_ON_CHARS}
    return text


def blocks_on_user_error(*, resolve: bool, reopen: bool) -> dict[str, Any] | None:
    """הסירוב לסימון "עצר ומחכה לך" (:data:`BLOCKS_ON_USER_FIELD`) בצירוף הזה — או ``None`` כשהסימון מותר.

    **הכלל במקום אחד** (R6): ה-MCP שואל אותו בשלב הקלט, לפני שהוא נוגע במסד, ו-:func:`add_comment` שואל אותו שוב
    לפני הכתיבה. הסימון אומר "העבודה שלי עצרה עד שתענה", ולכן הוא סותר כל כתיבה שמשאירה את השרשור סגור: סגירה
    (``resolve``) אינה יכולה לחכות לתשובה, וגם תשובה עם ``reopen=False`` — שמשאירה שרשור שנפתר נפתר — אינה יכולה.
    """
    if resolve:
        return {"ok": False, "error": "blocks_on_user_with_resolve"}
    if not reopen:
        return {"ok": False, "error": "blocks_on_user_with_reopen_false"}
    return None


def _checked_blocks(blocks_on_user: Any, author: dict[str, Any]) -> bool:
    """הסימון כפי שיישמר — ``ValueError`` על ערך שאינו ``bool``, או על סימון של תגובה שאינה של סוכן.

    הערך מגיע מהקוד שלנו (ה-MCP בודק את הקלט של הסוכן לפני שהוא מגיע לכאן, והוובאפ אינו מסמן), ולכן ערך שגוי הוא
    באג אצל הקורא ועולה, כמו :func:`_checked_author`: **רק סוכן עוצר ומחכה למשתמש** — המשתמש אינו מחכה לעצמו.
    """
    if not isinstance(blocks_on_user, bool):
        raise ValueError("blocks_on_user must be a bool")
    if blocks_on_user and author.get("kind") != AUTHOR_AGENT:
        raise ValueError("only an agent's comment can block on the user")
    return blocks_on_user


def normalize_client_name(value: Any) -> str | None:
    """שם הלקוח לשמירה ליד תגובת סוכן — שורה אחת, עד :data:`MAX_CLIENT_NAME_CHARS` תווים.

    ``None`` כשאין שם שמיש (לא מחרוזת, ריק, או לא ניתן לקידוד) — ואז התגובה מוצגת
    כ-:data:`UNKNOWN_AGENT_LABEL`. הקיצוץ הוא של תווית ולא של תוכן.
    """
    if not isinstance(value, str) or not utf8_encodable(value):
        return None
    text = canonical_title_text(value)
    return text[:MAX_CLIENT_NAME_CHARS] or None


# -- מי כתב ------------------------------------------------------------------


def agent_author(*, client: Any, working_on: str) -> dict[str, Any]:
    """הכותב של תגובת סוכן. ``client`` הוא שם הלקוח **מהחיבור** — לעולם לא מפרמטר של הכלי.

    ``working_on`` הוא הערך ש-:func:`working_on_or_error` החזיר.
    """
    return {"kind": AUTHOR_AGENT, "client": normalize_client_name(client), "working_on": working_on}


def user_author() -> dict[str, Any]:
    """הכותב של תגובה מהוובאפ — המשתמש עצמו."""
    return {"kind": AUTHOR_USER, "client": None, "working_on": None}


def _checked_author(author: Any) -> dict[str, Any]:
    """הכותב כפי שיישמר — ``ValueError`` על צורה שאינה של :func:`agent_author` / :func:`user_author`.

    הכותב נבנה תמיד בקוד שלנו, ולכן צורה שגויה היא באג אצל הקורא ועולה, ולא קלט לסרב לו.
    """
    if not isinstance(author, Mapping) or author.get("kind") not in _AUTHOR_KINDS:
        raise ValueError("author must come from agent_author() or user_author()")
    clean = {key: author.get(key) for key in _AUTHOR_FIELDS}
    if clean["kind"] == AUTHOR_USER:
        if clean["client"] is not None or clean["working_on"] is not None:
            raise ValueError("a user author carries no client and no working_on")
        return clean
    working_on = clean["working_on"]
    if not isinstance(working_on, str) or working_on != working_on_or_error(working_on):
        raise ValueError("an agent author needs working_on from working_on_or_error()")
    if clean["client"] is not None and clean["client"] != normalize_client_name(clean["client"]):
        raise ValueError("an agent author's client must come from normalize_client_name()")
    return clean


def author_label(author: Any, *, user_name: str) -> str:
    """השם שמוצג ליד תגובה — הטבלה "מי כתב" שבאפיון, במקום אחד.

    משתמש ← ``user_name`` (מה שהוובאפ יודע עליו). סוכן ← השם המקוצר ללקוח מוכר
    (:data:`AGENT_CLIENT_LABELS`), שם הלקוח כמו שהוא לכל לקוח אחר, ו-
    :data:`UNKNOWN_AGENT_LABEL` כשהלקוח לא נודע. ``working_on`` אינו חלק מהשם: הוא מוצג לידו.
    """
    author = author if isinstance(author, Mapping) else {}
    if author.get("kind") == AUTHOR_USER:
        return user_name
    client = author.get("client")
    if not isinstance(client, str) or not client:
        return UNKNOWN_AGENT_LABEL
    return AGENT_CLIENT_LABELS.get(client, client)


# -- המסמך ---------------------------------------------------------------------


def thread_scope(user_id: int, note_id: str) -> dict[str, Any]:
    """המסנן של כל השרשורים של פתק אחד של משתמש אחד — הבסיס של כל פעולה על פתק אחד כאן.

    שתי הקריאות שעוברות על כמה פתקים, :func:`open_thread_counts` ו-:func:`pending_for_agent`,
    אינן בנויות עליו: הן תחומות למשתמש, ולא לפתק אחד (ראו בראש המודול).
    """
    return {"user_id": int(user_id), "note_id": _canonical_note_id(note_id)}


def _now(now: datetime | None) -> datetime:
    """הרגע של הכתיבה, ב-UTC עם אזור זמן (R7). ``now`` שהועבר חייב לשאת אזור זמן."""
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(timezone.utc)


def _new_comment(author: dict[str, Any], body: str, now: datetime, *, blocks_on_user: bool = False) -> dict[str, Any]:
    """תגובה חדשה. ``blocks_on_user`` (אחרי :func:`_checked_blocks`) — השדה נכתב רק כשהוא ``True``."""
    from bson import ObjectId  # נטען כאן: המודול טהור בזמן הייבוא

    comment: dict[str, Any] = {"id": str(ObjectId()), "author": dict(author), "body": body, "created_at": now}
    if blocks_on_user:
        comment[BLOCKS_ON_USER_FIELD] = True
    return comment


def is_deleted_comment(comment: Any) -> bool:
    """האם התגובה היא "התגובה נמחקה" — המקום שבו תגובה שנמחקה עומדת כשהיא הייתה היחידה בשרשור.

    **ההגדרה במקום אחד** (R6): הוובאפ, ה-MCP ושולח ההתראות שואלים כאן, ולא בודקים שדה בעצמם.
    "התגובה נמחקה" נכתבת רק ב-:func:`delete_comment`, ונושאת רק ``id``, ``created_at`` ו-
    ``deleted_at``: הגוף והכותב נמחקים מהמסד באמת, ולא רק מוסתרים. היא נשארת במקומה גם כשנכתבת
    אחריה תגובה חדשה (הכרעת המשתמש), ואין דרך למחוק או לערוך אותה.
    """
    return isinstance(comment, Mapping) and comment.get("deleted_at") is not None


def _revised(write: Any) -> Any:
    """מה שנכתב, יחד עם עליית גרסת השרשור באחת — **המקום היחיד** שבו הגרסה עולה.

    שלוש צורות של כתיבה, ולכל אחת הדרך שלה: מסמך חדש (``insert_one``) מקבל ``revision: 1`` —
    הכתיבה הראשונה, מאפס; עדכון באופרטורים מקבל ``$inc`` על השדה, לצד ``$inc`` שכבר יש בו; ו-pipeline
    (:func:`_delete_comment_pipeline`) מקבל שלב אחרון שמוסיף אחד לערך שבמסד, ואפס כשהשדה חסר. בכל
    הצורות העלייה היא חלק מאותה פעולה, ולכן אין רגע שבו השרשור השתנה והגרסה עוד לא.

    צורה אחרת — מילון ריק, או מילון שמערבב שדות ואופרטורים (מונגו דוחה את שניהם) — נזרקת כאן,
    ולא נכתבת בלי גרסה.
    """
    if isinstance(write, list):
        current = {"$ifNull": [f"${_REVISION_FIELD}", 0]}
        return [*write, {"$set": {_REVISION_FIELD: {"$add": [current, 1]}}}]
    if not isinstance(write, Mapping) or not write:
        raise ValueError("_revised needs a new document, an operator update or a pipeline")
    operators = [isinstance(key, str) and key.startswith("$") for key in write]
    if all(operators):
        return {**write, "$inc": {**(write.get("$inc") or {}), _REVISION_FIELD: 1}}
    if any(operators):
        raise ValueError("_revised got a document mixed with update operators")
    return {**write, _REVISION_FIELD: 1}


def thread_revision(row: Any) -> int:
    """גרסת השרשור — כמה כתיבות עברו עליו (:func:`_revised`). מסמך שנכתב לפני שהשדה נוסף נקרא
    כאפס, ו-``$inc`` הראשון עליו כותב 1 — כלומר אותה ספירה, בלי מיגרציה."""
    value = row.get(_REVISION_FIELD) if isinstance(row, Mapping) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _thread_oid(thread_id: Any) -> Any:
    """``ObjectId`` של שרשור מהקלט — או ``None`` כשאינו בצורת מזהה."""
    canonical = parse_thread_id(thread_id)
    if canonical is None:
        return None
    from bson import ObjectId

    return ObjectId(canonical)


def _primary(coll: Any) -> Any:
    """``coll`` לקריאה מה-primary — לקריאה החוזרת אחרי ``insert_one``.

    ``ReadPreference.PRIMARY`` דרך ``Collection.with_options`` (pymongo 4.15.3) — אותה קריאה
    של ``ProductionBackend._primary_reader`` ב-``mcp_server/backend.py``, שאינו נגיש מכאן
    (הוובאפ אינו מייבא את ``mcp_server``). נקשר **לפני** ה-insert, מאותו נימוק שכתוב שם:
    אוסף בלי ``with_options`` נופל לפני שנכתב דבר, ולא אחרי.
    """
    from pymongo import ReadPreference

    return coll.with_options(read_preference=ReadPreference.PRIMARY)


# -- כתיבה ---------------------------------------------------------------------


def create_thread(
    coll: Any,
    *,
    user_id: int,
    note_id: str,
    author: Any,
    body: Any,
    blocks_on_user: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """שרשור חדש על פתק, עם התגובה הראשונה שלו — פתוח, והכותב שלו הוא האחרון.

    ``blocks_on_user`` — התגובה הראשונה מסומנת "עצר ומחכה לך" (:data:`BLOCKS_ON_USER_FIELD`), ו-
    :data:`LAST_BLOCKS_ON_USER_FIELD` נכתב באותו מסמך.

    **התשובה נבנית מקריאה חוזרת** לפי ה-``_id`` שה-insert החזיר, מה-primary: ``insert_one``
    מחזיר מזהה ולא מסמך, והכלל הוא לקרוא את המצב ולא להדהד את הבקשה. כשהקריאה החוזרת
    נכשלת בשגיאת מסד, או לא מוצאת את השרשור, הכתיבה עדיין קרתה — ולכן ``ok: true`` עם
    ``thread: None``, ושורת ``WARNING``. כך עושה גם ``_created_note_answer`` בפתקים: סוכן
    שהיה מקבל ``ok: false`` היה פותח שרשור שני.

    :returns: ``{"ok": True, "action": "created", "thread": <מסמך או None>, "thread_id",
        "comment_id"}``, או מילון שגיאה של :func:`comment_body_error`.
    """
    from pymongo.errors import PyMongoError

    refused = comment_body_error(body)
    if refused:
        return refused
    scope = thread_scope(user_id, note_id)
    author = _checked_author(author)
    blocks = _checked_blocks(blocks_on_user, author)
    when = _now(now)
    comment = _new_comment(author, body, when, blocks_on_user=blocks)
    doc = {
        **scope,
        "status": STATUS_OPEN,
        "resolved_by": None,
        "resolved_at": None,
        "last_author_kind": author["kind"],
        LAST_BLOCKS_ON_USER_FIELD: blocks,
        "last_at": when,
        "comment_count": 1,
        "body_bytes": body_wire_bytes(body),
        "comments": [comment],
        "created_at": when,
    }
    read_back = _primary(coll)
    inserted_id = coll.insert_one(_revised(doc)).inserted_id
    try:
        stored = read_back.find_one({**scope, "_id": inserted_id})
    except PyMongoError:
        # "לא הצלחתי לקרוא" — בדיוק מה ש-``thread: None`` מתאר. המזהים בלבד, בלי גוף (K13).
        logger.warning("note_threads: could not read back the created thread (_id=%s)",
                       inserted_id, exc_info=True)
        stored = None
    else:
        if stored is None:
            logger.warning("note_threads: the created thread was not found on read-back (_id=%s)",
                           inserted_id)
    return {
        "ok": True,
        "action": "created",
        "thread": stored,
        "thread_id": str(inserted_id),
        "comment_id": comment["id"],
    }


def add_comment(
    coll: Any,
    *,
    user_id: int,
    note_id: str,
    thread_id: Any,
    author: Any,
    body: Any,
    reopen: bool = True,
    blocks_on_user: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """תשובה בשרשור קיים — פעולה אטומית אחת.

    ``reopen=True`` (ברירת המחדל, לפי ההחלטה שבפתק על האפיון) פותח שרשור שנפתר: הסטטוס
    חוזר ל-``open`` ו-``resolved_by`` / ``resolved_at`` מתאפסים — באותו עדכון שדוחף את
    התגובה. על שרשור פתוח אלה אותם ערכים, ולכן הפילטר אינו תלוי בסטטוס ואין כאן מרוץ על
    הסטטוס. ``reopen=False`` עונה בלי לגעת בסטטוס, ו-``last_author_kind`` / ``last_at``
    מתעדכנים בכל מקרה: הם מתארים את התגובה האחרונה, לא את הסטטוס. וכך גם
    :data:`LAST_BLOCKS_ON_USER_FIELD`: תשובה בלי סימון מכבה אותו, כי היא האחרונה עכשיו.

    ``blocks_on_user`` — התשובה מסומנת "עצר ומחכה לך". עם ``reopen=False`` זה סירוב (:func:`blocks_on_user_error`):
    שרשור שנשאר נפתר אינו יכול לחכות לתשובה.

    הפילטר נושא את שתי התקרות (:data:`MAX_COMMENTS_PER_THREAD`, :data:`MAX_THREAD_BODY_BYTES`),
    ולכן שתי תשובות מקבילות אינן יכולות לעבור אותן יחד.
    """
    refused = comment_body_error(body)
    if refused:
        return refused
    oid = _thread_oid(thread_id)
    if oid is None:
        return {"ok": False, "error": "invalid_thread_id"}
    scope = thread_scope(user_id, note_id)
    author = _checked_author(author)
    blocks = _checked_blocks(blocks_on_user, author)
    if blocks:
        refused = blocks_on_user_error(resolve=False, reopen=reopen is not False)
        if refused:
            return refused
    when = _now(now)
    comment = _new_comment(author, body, when, blocks_on_user=blocks)
    cost = body_wire_bytes(body)
    fields: dict[str, Any] = {"last_author_kind": author["kind"], LAST_BLOCKS_ON_USER_FIELD: blocks, "last_at": when}
    if reopen is not False:
        fields.update(status=STATUS_OPEN, resolved_by=None, resolved_at=None)
    update = {
        "$push": {"comments": comment},
        "$inc": {"comment_count": 1, "body_bytes": cost},
        "$set": fields,
    }
    return _apply(coll, scope, oid, update, require_status=None, adds_bytes=cost,
                  comment_id=comment["id"], action="replied")


def resolve_thread(
    coll: Any,
    *,
    user_id: int,
    note_id: str,
    thread_id: Any,
    author: Any,
    body: Any = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """סגירת שרשור פתוח. ``body`` אופציונלי — משפט סיכום, שנשמר כתגובה אחרונה **באותה פעולה**.

    נשמר מי סגר (``resolved_by``: ``kind``, ``client``, ``working_on`` — אותם שדות של כותב)
    ומתי. שרשור שכבר נפתר עונה ``already_resolved`` ושום דבר לא נכתב, גם לא הסיכום.
    בלי ``body`` אין תגובה חדשה, ולכן ``last_author_kind`` / ``last_at`` אינם זזים.

    **משפט הסיכום אינו מסומן לעולם** (:func:`blocks_on_user_error` — סגירה אינה מחכה לתשובה), ולכן כשהוא נכתב
    :data:`LAST_BLOCKS_ON_USER_FIELD` נכבה באותה פעולה. בלי זה, שרשור שתגובה מסומנת עמדה בו לפני הסיכום היה
    חוזר לדפוק אחרי פתיחה מחדש (:func:`reopen_thread`), כשהתגובה האחרונה בו היא הסיכום.
    """
    oid = _thread_oid(thread_id)
    if oid is None:
        return {"ok": False, "error": "invalid_thread_id"}
    if body is not None:
        refused = comment_body_error(body)
        if refused:
            return refused
    scope = thread_scope(user_id, note_id)
    author = _checked_author(author)
    when = _now(now)
    fields: dict[str, Any] = {
        "status": STATUS_RESOLVED,
        "resolved_by": {key: author[key] for key in _AUTHOR_FIELDS},
        "resolved_at": when,
    }
    update: dict[str, Any] = {"$set": fields}
    comment_id: str | None = None
    cost: int | None = None
    if body is not None:
        comment = _new_comment(author, body, when)
        cost = body_wire_bytes(body)
        comment_id = comment["id"]
        fields.update({"last_author_kind": author["kind"], LAST_BLOCKS_ON_USER_FIELD: False, "last_at": when})
        update["$push"] = {"comments": comment}
        update["$inc"] = {"comment_count": 1, "body_bytes": cost}
    return _apply(coll, scope, oid, update, require_status=STATUS_OPEN, adds_bytes=cost,
                  comment_id=comment_id, action="resolved")


def reopen_thread(coll: Any, *, user_id: int, note_id: str, thread_id: Any) -> dict[str, Any]:
    """פתיחה מחדש של שרשור שנפתר, בלי תגובה — כפתור "פתיחה מחדש" שבעיצוב.

    ``last_author_kind`` אינו זז: הוא מתאר את התגובה האחרונה, ופתיחה אינה תגובה. שרשור
    פתוח עונה ``not_resolved``.
    """
    oid = _thread_oid(thread_id)
    if oid is None:
        return {"ok": False, "error": "invalid_thread_id"}
    scope = thread_scope(user_id, note_id)
    update = {"$set": {"status": STATUS_OPEN, "resolved_by": None, "resolved_at": None}}
    return _apply(coll, scope, oid, update, require_status=STATUS_RESOLVED, adds_bytes=None,
                  comment_id=None, action="reopened")


def resolve_open_threads(
    coll: Any, *, user_id: int, note_id: str, author: Any, now: datetime | None = None
) -> int:
    """סוגר כ"נפתר" את **כל** השרשורים הפתוחים של פתק אחד, ומחזיר כמה נסגרו.

    הקורא היחיד הוא העברת פתק לארכיון בוובאפ (``webapp/sticky_notes_api.py:archive_note``),
    **אחרי** שההעברה עצמה נכתבה: פתק בארכיון אינו ממתין לתגובה, ולכן השרשורים שלו יורדים
    משורת הפריימר (:func:`pending_for_agent` מחזיר פתוחים בלבד). כמו :func:`resolve_thread`
    בלי ``body``: נשמרים ``resolved_by`` ו-``resolved_at``, ואין תגובה חדשה — ולכן
    ``last_author_kind`` / ``last_at`` אינם זזים.

    ``update_many`` אחד, והפילטר דורש ``status`` פתוח: שרשור שנסגר או נפתח מחדש בינתיים
    אינו נדרס, ושרשור שנפתר כבר אינו נספר. שרשור שסוכן או המשתמש יפתחו על הפתק **אחרי**
    ההעברה נשאר פתוח — זו פעולה חדשה, ולא חלק מההעברה. כשל של המסד עולה לקורא.
    """
    scope = thread_scope(user_id, note_id)
    author = _checked_author(author)
    when = _now(now)
    result = coll.update_many(
        {**scope, "status": STATUS_OPEN},
        _revised({"$set": {
            "status": STATUS_RESOLVED,
            "resolved_by": {key: author[key] for key in _AUTHOR_FIELDS},
            "resolved_at": when,
        }}),
    )
    return int(result.modified_count)


def edit_comment(
    coll: Any,
    *,
    user_id: int,
    note_id: str,
    thread_id: Any,
    comment_id: Any,
    body: Any,
    now: datetime | None = None,
) -> dict[str, Any]:
    """עריכת תגובה של המשתמש — הגוף מוחלף, ו-``edited_at`` נרשם. **רק תגובה שכתב המשתמש.**

    הכלל "עורכים רק תגובה של המשתמש" יושב **בפילטר** (``author.kind``), ולא רק בממשק: תגובה של
    סוכן עונה ``comment_not_editable``, ו"התגובה נמחקה" — ``comment_not_found``. הגוף החדש עובר
    את :func:`comment_body_error`, כמו תגובה חדשה.

    **עריכה אינה פעילות חדשה** (הכרעת המשתמש): ``last_at``, ``last_author_kind``, :data:`LAST_BLOCKS_ON_USER_FIELD`
    והסטטוס אינם זזים — השרשור נשאר במקומו בסדר, "מחכה לך", "עצר ומחכה לך" והפריימר אינם משתנים, שרשור שנפתר נשאר נפתר,
    ואין התראה (היא נשלחת רק על תגובת סוכן שנכתבה, ב-MCP). גוף זהה לשמור אינו נכתב כלל ועונה
    ``action: "unchanged"``, כדי ש"נערכה" לא יופיע על תגובה שלא השתנתה.

    **``body_bytes`` מהגוף שבמסד** (``write-from-cached-read``): התגובה נקראת קודם, ההפרש מחושב
    מהגוף השמור, וה-CAS נושא את אותו גוף — עריכה מקבילה שהחליפה אותו מכשילה את הפילטר, הקריאה
    חוזרת והחישוב נעשה מחדש. התוספת לגודל נבדקת מול :data:`MAX_THREAD_BODY_BYTES` בפילטר.

    :returns: ``{"ok": True, "action": "edited" | "unchanged", "thread", "thread_id",
        "comment_id"}`` — ``thread`` הוא מה שהמסד החזיר, עם התגובה שנערכה בלבד ב-``comments``
        (:func:`stored_comment`) — או מילון שגיאה.
    """
    refused = comment_body_error(body)
    if refused:
        return refused
    oid = _thread_oid(thread_id)
    if oid is None:
        return {"ok": False, "error": "invalid_thread_id"}
    cid = _hex_id(comment_id)
    if cid is None:
        return {"ok": False, "error": "invalid_comment_id"}
    from pymongo import ReturnDocument

    base = {**thread_scope(user_id, note_id), "_id": oid}
    when = _now(now)
    cost = body_wire_bytes(body)
    projection = _one_comment_projection(cid)
    for _attempt in range(_CAS_ATTEMPTS):
        current = coll.find_one(base, projection)
        refused = _comment_refusal(current, editing=True)
        if refused is not None:
            return refused
        old = current["comments"][0].get("body")
        ok = {"ok": True, "thread_id": str(oid), "comment_id": cid}
        if old == body:
            return {**ok, "action": "unchanged", "thread": current}
        delta = cost - (body_wire_bytes(old) if isinstance(old, str) else 0)
        used = current.get("body_bytes")
        if delta > 0 and isinstance(used, int) and used + delta > MAX_THREAD_BODY_BYTES:
            return {"ok": False, "error": "thread_too_long", "max_bytes": MAX_THREAD_BODY_BYTES}
        cas: dict[str, Any] = {
            **base,
            "comments": {"$elemMatch": {"id": cid, "author.kind": AUTHOR_USER, "body": old}},
        }
        if delta > 0:
            cas["body_bytes"] = {"$lte": MAX_THREAD_BODY_BYTES - delta}
        stored = coll.find_one_and_update(
            cas,
            _revised({"$set": {"comments.$.body": body, "comments.$.edited_at": when}, "$inc": {"body_bytes": delta}}),
            projection=projection,
            return_document=ReturnDocument.AFTER,
        )
        if stored is not None:
            return {**ok, "action": "edited", "thread": stored}
    logger.warning("note_threads: edit_comment kept missing its CAS after %d attempts (_id=%s)",
                   _CAS_ATTEMPTS, oid)
    return {"ok": False, "error": "conflict"}


def delete_comment(
    coll: Any,
    *,
    user_id: int,
    note_id: str,
    thread_id: Any,
    comment_id: Any,
    now: datetime | None = None,
) -> dict[str, Any]:
    """מחיקת תגובה — של המשתמש או של סוכן: המשתמש הוא בעל הפתק (הכרעת המשתמש).

    **כשיש בשרשור עוד משהו** (תגובות, או "התגובה נמחקה" שקדמה) התגובה יורדת מהמערך. **כשהיא
    היחידה** היא מוחלפת ב"התגובה נמחקה" (:func:`is_deleted_comment`): השרשור נשאר, והמספרים של
    השרשורים — שנגזרים מסדר היצירה שלהם (:func:`_numbered`) — אינם זזים. ההכרעה בין השניים נעשית
    **בתוך העדכון**, מהמערך שבמסד ברגע הכתיבה, ולא מספירה שנקראה קודם.

    הכול עדכון אחד ב-pipeline: באותה פעולה המסד מחשב מחדש מהמערך שנשאר את ``comment_count``,
    ``deleted_count``, ``last_at``, ``last_author_kind`` ו-:data:`LAST_BLOCKS_ON_USER_FIELD` (של הרשומה האחרונה במערך —
    "התגובה נמחקה" אינה נושאת כותב ואינה מסומנת, ולכן שרשור שזה כל מה שיש בו אינו מחכה לאף אחד: לא "מחכה לך" ולא שורה
    בפריימר, עד שמישהו כותב בו שוב). מחיקה של התגובה המסומנת, כשהיא האחרונה, מכבה כך את "עצר ומחכה לך" — והתגובה
    שנשארה אחרונה קובעת אם השרשור עדיין מחכה. ``body_bytes`` יורד בגודל של הגוף **שנקרא מהמסד**, וה-CAS
    נושא את אותו גוף — כמו ב-:func:`edit_comment`.

    "התגובה נמחקה" עצמה אינה נמחקת שוב: ``comment_not_found``.

    :returns: ``{"ok": True, "action": "comment_deleted", "thread", "thread_id",
        "deleted_comment_id", "removed", "comment_id"}`` — ``removed`` אומר אם התגובה ירדה
        מהמערך (``True``) או הוחלפה ב"התגובה נמחקה" (``False``), ו-``comment_id`` הוא המזהה של
        "התגובה נמחקה" כשהיא נכתבה (ואז :func:`stored_comment` מחזיר אותה), ו-``None`` כשהתגובה
        ירדה — אז לא נכתבה שום תגובה. או מילון שגיאה.
    """
    oid = _thread_oid(thread_id)
    if oid is None:
        return {"ok": False, "error": "invalid_thread_id"}
    cid = _hex_id(comment_id)
    if cid is None:
        return {"ok": False, "error": "invalid_comment_id"}
    from pymongo import ReturnDocument

    base = {**thread_scope(user_id, note_id), "_id": oid}
    when = _now(now)
    projection = _one_comment_projection(cid)
    for _attempt in range(_CAS_ATTEMPTS):
        current = coll.find_one(base, projection)
        refused = _comment_refusal(current, editing=False)
        if refused is not None:
            return refused
        old = current["comments"][0].get("body")
        cost = body_wire_bytes(old) if isinstance(old, str) else 0
        stored = coll.find_one_and_update(
            {**base, "comments": {"$elemMatch": {"id": cid, "body": old}}},
            _revised(_delete_comment_pipeline(cid, cost, when)),
            projection=projection,
            return_document=ReturnDocument.AFTER,
        )
        if stored is not None:
            placeholder = any(isinstance(c, Mapping) and c.get("id") == cid for c in stored.get("comments") or [])
            return {
                "ok": True,
                "action": "comment_deleted",
                "thread": stored,
                "thread_id": str(oid),
                "deleted_comment_id": cid,
                "removed": not placeholder,
                "comment_id": cid if placeholder else None,
            }
    logger.warning("note_threads: delete_comment kept missing its CAS after %d attempts (_id=%s)",
                   _CAS_ATTEMPTS, oid)
    return {"ok": False, "error": "conflict"}


def _one_comment_projection(comment_id: str) -> dict[str, Any]:
    """היטלה של תגובה אחת לפי מזהה (``$elemMatch``) ושל מה שתשובה לשינוי שלה צריכה
    (:data:`_COMMENT_CHANGE_FIELDS`) — לא השרשור כולו, שיכול להגיע ל-:data:`MAX_THREAD_BODY_BYTES`.

    **``$elemMatch`` מחזיר את האיבר הראשון שתואם**, ולכן המזהה חייב להיות ייחודי בשרשור. הוא
    ייחודי מבנייתו — ``str(ObjectId())`` חדש לכל תגובה (:func:`_new_comment`), ושום כתיבה אינה
    משכפלת תגובה — ולא מאינדקס.
    """
    return {"comments": {"$elemMatch": {"id": comment_id}}, **{field: 1 for field in _COMMENT_CHANGE_FIELDS}}


def _comment_refusal(current: Any, *, editing: bool) -> dict[str, Any] | None:
    """למה אי אפשר לשנות את התגובה, לפי מה שנקרא עכשיו מהמסד — או ``None`` כשאפשר.

    ``current`` הוא השרשור עם התגובה המבוקשת בלבד ב-``comments`` (:func:`_one_comment_projection`).
    """
    if not isinstance(current, Mapping):
        return {"ok": False, "error": "thread_not_found"}
    comments = current.get("comments")
    comment = comments[0] if isinstance(comments, list) and comments else None
    if not isinstance(comment, Mapping) or is_deleted_comment(comment):
        return {"ok": False, "error": "comment_not_found"}
    author = comment.get("author")
    if editing and not (isinstance(author, Mapping) and author.get("kind") == AUTHOR_USER):
        return {"ok": False, "error": "comment_not_editable"}
    return None


def _delete_comment_pipeline(comment_id: str, cost: int, now: datetime) -> list[dict[str, Any]]:
    """העדכון של :func:`delete_comment`: הורדה או "התגובה נמחקה", והשדות הנגזרים מהמערך שנשאר.

    **ערכים מבחוץ עטופים ב-``$literal``**: בתוך ביטוי של pipeline מחרוזת שמתחילה ב-``$`` היא נתיב
    שדה. המזהה כבר נבדק לצורתו (24 תווי hex) והזמן הוא תאריך, ולכן זה אינו קורה היום — העטיפה
    מבטיחה שגם שינוי עתידי לא יהפוך ערך לנתיב.
    """
    cid = {"$literal": comment_id}
    last = {"$arrayElemAt": ["$comments", -1]}
    return [
        {"$set": {"comments": {"$cond": [
            {"$gt": [{"$size": "$comments"}, 1]},
            {"$filter": {"input": "$comments", "cond": {"$ne": ["$$this.id", cid]}}},
            {"$map": {"input": "$comments", "in": {"$cond": [
                {"$eq": ["$$this.id", cid]},
                {"id": "$$this.id", "created_at": "$$this.created_at", "deleted_at": {"$literal": now}},
                "$$this",
            ]}}},
        ]}}},
        {"$set": {
            "comment_count": {"$size": "$comments"},
            "deleted_count": {"$size": {"$filter": {
                "input": "$comments",
                "cond": {"$ne": [{"$type": "$$this.deleted_at"}, "missing"]},
            }}},
            "body_bytes": {"$subtract": ["$body_bytes", cost]},
            "last_at": {"$let": {"vars": {"last": last}, "in": "$$last.created_at"}},
            "last_author_kind": {"$let": {"vars": {"last": last}, "in": {"$ifNull": ["$$last.author.kind", None]}}},
            # ``$eq`` מול ``true`` ולא קריאת השדה: לתגובה שלא סומנה ול"התגובה נמחקה" אין את השדה בכלל, ואז ``$eq``
            # נותן ``false`` — כמו שכל כותב אחר כאן כותב, ולא ``null`` שהיה נשמר במקום "לא".
            LAST_BLOCKS_ON_USER_FIELD: {"$let": {"vars": {"last": last},
                                                 "in": {"$eq": [f"$$last.{BLOCKS_ON_USER_FIELD}", True]}}},
        }},
    ]


def _apply(
    coll: Any,
    scope: dict[str, Any],
    oid: Any,
    update: dict[str, Any],
    *,
    require_status: str | None,
    adds_bytes: int | None,
    comment_id: str | None,
    action: str,
) -> dict[str, Any]:
    """עדכון CAS אחד על שרשור, ומה שהמסד השאיר אחריו.

    הפילטר הוא התחום (משתמש, פתק, שרשור), ועוד מה שהפעולה דורשת: הסטטוס, והמקום לתגובה
    כשהיא מוסיפה אחת. ``ReturnDocument.AFTER`` מחזיר את המצב שהכתיבה **הזו** השאירה, וההיטלה
    מחזירה רק את התגובה האחרונה — זו שנדחפה כאן: ``$push`` מוסיף בסוף, והפעולה אטומית.

    ``None`` מהמסד הוא כשל ולא "בסדר" (K11): קוראים את השרשור שוב ומסווגים. כשהסיווג אינו
    מוצא סיבה — המצב זז בין שתי הקריאות — שולחים שוב, עד :data:`_CAS_ATTEMPTS`, ואז ``conflict``.
    """
    from pymongo import ReturnDocument

    base = {**scope, "_id": oid}
    cas = dict(base)
    if require_status is not None:
        cas["status"] = require_status
    if adds_bytes is not None:
        cas["comment_count"] = {"$lt": MAX_COMMENTS_PER_THREAD}
        cas["body_bytes"] = {"$lte": MAX_THREAD_BODY_BYTES - adds_bytes}
    projection = {"comments": {"$slice": -1}} if comment_id is not None else {"comments": 0}
    for _attempt in range(_CAS_ATTEMPTS):
        stored = coll.find_one_and_update(
            cas, _revised(update), projection=projection, return_document=ReturnDocument.AFTER
        )
        if stored is not None:
            return {"ok": True, "action": action, "thread": stored, "thread_id": str(oid),
                    "comment_id": comment_id}
        current = coll.find_one(base, {"status": 1, "comment_count": 1, "body_bytes": 1})
        refused = _why_not(current, require_status, adds_bytes)
        if refused is not None:
            return refused
    logger.warning("note_threads: %s kept missing its CAS after %d attempts (_id=%s)",
                   action, _CAS_ATTEMPTS, oid)
    return {"ok": False, "error": "conflict"}


def _why_not(current: Any, require_status: str | None, adds_bytes: int | None) -> dict[str, Any] | None:
    """למה עדכון ה-CAS לא תפס — או ``None`` כשהמצב שנקרא היה מאפשר אותו (הוא זז בינתיים)."""
    if not isinstance(current, Mapping):
        return {"ok": False, "error": "thread_not_found"}
    status = current.get("status")
    if require_status == STATUS_OPEN and status == STATUS_RESOLVED:
        return {"ok": False, "error": "already_resolved"}
    if require_status == STATUS_RESOLVED and status == STATUS_OPEN:
        return {"ok": False, "error": "not_resolved"}
    if adds_bytes is not None:
        count = current.get("comment_count")
        used = current.get("body_bytes")
        if isinstance(count, int) and count >= MAX_COMMENTS_PER_THREAD:
            return {"ok": False, "error": "thread_full", "max": MAX_COMMENTS_PER_THREAD}
        if isinstance(used, int) and used + adds_bytes > MAX_THREAD_BODY_BYTES:
            return {"ok": False, "error": "thread_too_long", "max_bytes": MAX_THREAD_BODY_BYTES}
    return None


def stored_comment(result: Mapping[str, Any]) -> dict[str, Any] | None:
    """התגובה שהפעולה כתבה, **כפי שהמסד החזיר אותה** — או ``None`` כשאינה בתשובה.

    ``result`` הוא מה ש-:func:`create_thread` / :func:`add_comment` / :func:`resolve_thread` /
    :func:`edit_comment` / :func:`delete_comment` החזירו. בשלוש הראשונות התגובה היא האחרונה
    במערך שחזר (``$slice: -1``); בעריכה — התגובה שנערכה, ובמחיקה — "התגובה נמחקה", כשנכתבה: שם
    ההיטלה מחזירה רק את התגובה עם המזהה (``$elemMatch``), ולא את האחרונה. ``None`` כשלא נכתבה
    תגובה (גם מחיקה שהורידה את התגובה), כשהקריאה החוזרת נכשלה, או כשהתגובה עם המזהה הזה אינה
    במה שחזר — את המקרה האחרון אטומיות של פעולה אחת שוללת, ולכן הוא נרשם ברמת ERROR: הקורא
    מדווח "לא ידוע" ולא תגובה של מישהו אחר כאילו היא שלו.
    """
    comment_id = result.get("comment_id")
    thread = result.get("thread")
    if not comment_id or not isinstance(thread, Mapping):
        return None
    for comment in reversed(thread.get("comments") or []):
        if isinstance(comment, Mapping) and comment.get("id") == comment_id:
            return dict(comment)
    logger.error("note_threads: comment %s is not in the stored thread %s", comment_id,
                 result.get("thread_id"))
    return None


def delete_note_threads(coll: Any, *, user_id: int, note_id: str) -> int:
    """מוחק את כל השרשורים של פתק, ומחזיר כמה נמחקו.

    הקורא היחיד הוא ראוט המחיקה בוובאפ, **אחרי** שמחיקת הפתק עצמו הצליחה — ראו בראש המודול.
    כשל של המסד עולה לקורא.
    """
    return int(coll.delete_many(thread_scope(user_id, note_id)).deleted_count)


def _backup_author(raw: Any) -> dict[str, Any] | None:
    """כותב מרשומת גיבוי, בנוי מחדש דרך :func:`user_author` / :func:`agent_author` — או ``None`` כשאינו תקין.

    לא :func:`_checked_author` ישירות: שם צורה שגויה היא באג אצל הקורא ונזרקת, וכאן היא קלט חיצוני
    שמסרבים לו. הבנייה מחדש עוברת באותם מנרמלים שהכתיבה הרגילה עוברת בהם (``working_on_or_error``,
    ``normalize_client_name``), ולכן הכותב שנשמר זהה בצורתו לכותב שנכתב מהוובאפ או מה-MCP.
    """
    if not isinstance(raw, Mapping):
        return None
    if raw.get("kind") == AUTHOR_USER:
        return user_author()
    if raw.get("kind") != AUTHOR_AGENT:
        return None
    working_on = working_on_or_error(raw.get("working_on"))
    if isinstance(working_on, dict):
        return None
    return agent_author(client=raw.get("client"), working_on=working_on)


def _backup_thread_doc(record: Any, *, scope: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """מסמך שרשור מרשומת גיבוי — ``(מסמך, None)``, או ``(None, סיבת_סירוב)``.

    **אף שדה נגזר אינו נלקח מהגיבוי.** ``comment_count``, ``deleted_count``, ``body_bytes``, ``last_at``,
    ``last_author_kind`` ו-:data:`LAST_BLOCKS_ON_USER_FIELD` מחושבים כאן מהתגובות עצמן, כמו שכל כתיבה אחרת במודול
    מחשבת אותם, כי התקרות נאכפות מולם: מונה שהגיע מקובץ ערוך היה פותח שרשור שעבר את
    :data:`MAX_THREAD_BODY_BYTES` בלי שאיש יידע.

    **סירוב לשרשור כולו, לא חיתוך** (``silent-truncation-at-sink``): תגובה אחת פסולה, או שרשור שעובר תקרה,
    מחזירים סיבה — והשרשור לא נכתב. שרשור חתוך היה נראה שלם ולא היה.
    """
    if not isinstance(record, Mapping):
        return None, "invalid_thread"
    status = record.get("status")
    if not isinstance(status, str) or status not in _STATUSES:
        return None, "invalid_status"
    raw_comments = record.get("comments")
    if not isinstance(raw_comments, list) or not raw_comments:
        return None, "invalid_comments"
    if len(raw_comments) > MAX_COMMENTS_PER_THREAD:
        return None, "too_many_comments"

    from bson import ObjectId  # נטען כאן: המודול טהור בזמן הייבוא

    comments: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    body_bytes = 0
    for raw in raw_comments:
        if not isinstance(raw, Mapping):
            return None, "invalid_comment"
        created_at = parse_backup_time(raw.get("created_at"))
        if created_at is None:
            return None, "invalid_comment"
        comment_id = _hex_id(raw.get("id"))
        if comment_id is None or comment_id in seen_ids:
            # מזהה תגובה נדרש רק להיות ייחודי בתוך השרשור (עריכה ומחיקה מאתרות לפיו); אין מי שמחזיק אותו מבחוץ.
            comment_id = str(ObjectId())
        seen_ids.add(comment_id)
        if raw.get("deleted_at") is not None:
            # "התגובה נמחקה" (:func:`is_deleted_comment`) — אותה צורה ש-:func:`delete_comment` כותב: בלי גוף ובלי כותב.
            deleted_at = parse_backup_time(raw.get("deleted_at"))
            if deleted_at is None:
                return None, "invalid_comment"
            comments.append({"id": comment_id, "created_at": created_at, "deleted_at": deleted_at})
            continue
        body = raw.get("body")
        if comment_body_error(body):
            return None, "invalid_comment"
        author = _backup_author(raw.get("author"))
        if author is None:
            return None, "invalid_comment"
        comment = {"id": comment_id, "author": author, "body": body, "created_at": created_at}
        # **הסימון "עצר ומחכה לך"** — ``True`` על תגובה של סוכן, כמו שהכתיבה הרגילה שומרת (:func:`_checked_blocks`).
        # ``False`` הוא "לא סומנה", ושדה שאינו נושא אותו. כל ערך אחר, או סימון על תגובה של המשתמש — סירוב, כמו בכל ערך
        # שנמצא ואינו תקין כאן: השמטה שקטה הייתה מורידה בשקט את מה שהסוכן ביקש, וקבלה הייתה שומרת מצב שהכתיבה אוסרת.
        mark = raw.get(BLOCKS_ON_USER_FIELD)
        if mark is True:
            if author["kind"] != AUTHOR_AGENT:
                return None, "invalid_comment"
            comment[BLOCKS_ON_USER_FIELD] = True
        elif mark is not None and mark is not False:
            return None, "invalid_comment"
        if raw.get("edited_at") is not None:
            # ``edited_at`` שנמצא ואינו זמן תקין — סירוב, כמו בכל חותמת זמן אחרת כאן. השמטה שקטה הייתה מציגה
            # תגובה שנערכה כאילו לא נערכה.
            edited_at = parse_backup_time(raw.get("edited_at"))
            if edited_at is None:
                return None, "invalid_comment"
            comment["edited_at"] = edited_at
        comments.append(comment)
        body_bytes += body_wire_bytes(body)
    if body_bytes > MAX_THREAD_BODY_BYTES:
        return None, "thread_too_long"

    resolved_by: dict[str, Any] | None = None
    resolved_at: datetime | None = None
    if status == STATUS_RESOLVED:
        resolver = _backup_author(record.get("resolved_by"))
        resolved_at = parse_backup_time(record.get("resolved_at"))
        if resolver is None or resolved_at is None:
            return None, "invalid_resolution"
        resolved_by = {key: resolver[key] for key in _AUTHOR_FIELDS}

    # ``created_at`` של השרשור: חסר ← זמן התגובה הראשונה, שהוא אותו רגע (:func:`create_thread` כותב את שניהם מאותו
    # שעון). **נמצא ואינו זמן תקין ← סירוב**, כמו כל חותמת זמן אחרת כאן: החלפה שקטה הייתה מזיזה את השרשור ברשימה.
    created_at = comments[0]["created_at"]
    if record.get("created_at") is not None:
        created_at = parse_backup_time(record.get("created_at"))
        if created_at is None:
            return None, "invalid_thread"

    last = comments[-1]
    deleted = sum(1 for comment in comments if is_deleted_comment(comment))
    doc: dict[str, Any] = {
        **scope,
        "status": status,
        "resolved_by": resolved_by,
        "resolved_at": resolved_at,
        # "התגובה נמחקה" אינה נושאת כותב — ``None``, כמו ש-:func:`_delete_comment_pipeline` כותב.
        "last_author_kind": (last.get("author") or {}).get("kind"),
        # ומאותה תגובה — האם היא מסומנת (:data:`LAST_BLOCKS_ON_USER_FIELD`), ולא מהגיבוי.
        LAST_BLOCKS_ON_USER_FIELD: last.get(BLOCKS_ON_USER_FIELD) is True,
        "last_at": last["created_at"],
        "comment_count": len(comments),
        "body_bytes": body_bytes,
        "comments": comments,
        "created_at": created_at,
    }
    if deleted:
        # כמו ב-:func:`delete_comment`: מסמך שלא נמחקה בו תגובה אינו נושא את השדה (:func:`live_comment_count`).
        doc["deleted_count"] = deleted
    return doc, None


def restore_threads(
    coll: Any, *, user_id: int, note_id: str, threads: Any, existing_note: bool = False
) -> dict[str, Any]:
    """כותב לפתק את השרשורים שלו מהגיבוי האישי. **הקורא היחיד: שחזור הגיבוי.**

    ``threads`` הוא מה ש-:func:`thread_backup_record` ייצא, אחרי סבב ב-JSON — כלומר קלט חיצוני, ולכן כל
    רשומה נבנית מחדש ונבדקת (:func:`_backup_thread_doc`). שרשור נכתב עם ``revision: 1`` (:func:`_revised`),
    כמו כל שרשור חדש, ולא נשלחת עליו התראה: זו לא תגובה חדשה, אלא החזרה של מה שכבר היה.

    **הזהות של שרשור היא ``backup_id`` שלו** (ה-``_id`` בחשבון שממנו גובה), והיא נשמרת על השרשור ששוחזר
    כ-``restored_from``. ``existing_note=True`` — הפתק כבר היה בחשבון (השחזור זיהה אותו לפי הזהות שלו): השרשורים
    שכבר עליו — לפי ``restored_from``, או לפי ה-``_id`` כששחזרו לאותו חשבון — אינם נכתבים שוב, וכך שחזור חוזר
    משלים רק את מה שחסר. שם רשומה בלי ``backup_id`` אינה נכתבת (``unidentified``): אי אפשר לדעת אם היא כבר שם.
    לפתק שנכתב עכשיו אין שרשורים, ולכן הבדיקה מדולגת. ``backup_id`` שחוזר בתוך הרשימה של אותו פתק נדחה
    (``duplicate_backup_id``): הייצוא כותב כל שרשור פעם אחת, ולכן זו רשומה פגומה ולא שרשור ששוחזר.

    **הבדיקה היא קריאה ואז כתיבה, בלי אינדקס ייחודי מאחוריה** — היא נכונה כי אין שני שחזורים מקבילים לאותו
    משתמש: שני הראוטים של השחזור תובעים את ``restore_jobs`` לפני שהם קוראים לשירות (``webapp/backup_api.py``).

    הקורא אחראי לכך שהפתק שייך ל-``user_id``.

    :returns: ``{"restored": <כמה נכתבו>, "already": <כמה כבר היו>, "refused": [<סיבה לכל שרשור שלא נכתב>]}``.
        סיבה היא קוד קצר (``invalid_comment``, ``thread_too_long``, ``write_failed``...). כשל מסד בשרשור אחד
        נרשם בלוג והשאר ממשיכים; כל חריגה אחרת — כולל כשל בקריאת השרשורים הקיימים — היא באג או תקלה, ועולה.
    """
    from pymongo.errors import PyMongoError

    scope = thread_scope(user_id, note_id)
    if not isinstance(threads, list):
        return {"restored": 0, "already": 0, "refused": ["invalid_threads"]}
    known: set[str] = set()
    if existing_note:
        for row in coll.find(scope, {"restored_from": 1}):
            known.add(str(row.get("_id")))
            if isinstance(row.get("restored_from"), str):
                known.add(row["restored_from"])
    restored = 0
    already = 0
    refused: list[str] = []
    # הזהויות שכבר הופיעו **בקלט הזה**. זהות שחוזרת בתוך אותו פתק אינה "כבר שוחזר" — הייצוא כותב כל ``_id`` פעם
    # אחת, ולכן זו רשומה ערוכה או פגומה, ונדחית בסיבה משלה במקום להיספר בשקט ב-``already``.
    seen: set[str] = set()
    for record in threads:
        identity = _hex_id(record.get("backup_id")) if isinstance(record, Mapping) else None
        if existing_note and identity is None:
            refused.append("unidentified")
            continue
        if identity is not None:
            if identity in seen:
                refused.append("duplicate_backup_id")
                continue
            seen.add(identity)
        if identity is not None and identity in known:
            already += 1
            continue
        doc, reason = _backup_thread_doc(record, scope=scope)
        if doc is None:
            refused.append(str(reason))
            continue
        if identity is not None:
            doc["restored_from"] = identity
        try:
            inserted_id = coll.insert_one(_revised(doc)).inserted_id
        except PyMongoError:
            # המזהים בלבד, בלי גופים (K13).
            logger.warning("note_threads: restoring a thread from a backup failed (note_id=%s)", note_id, exc_info=True)
            refused.append("write_failed")
            continue
        if inserted_id is None:
            refused.append("write_failed")
            continue
        if identity is not None:
            known.add(identity)
        restored += 1
    return {"restored": restored, "already": already, "refused": refused}


# -- קריאה ---------------------------------------------------------------------


def _numbered(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """מוסיף לכל שורה ``number`` — "שרשור N" שבעיצוב: המקום ברשימה ועוד אחד.

    השורות מגיעות ממוינות ``(created_at, _id)`` מהמסד; ``_id`` שובר שוויון באותה אלפית שנייה,
    כך שהסדר קבוע בין קריאות (``unsorted-representative``). המספר אינו נשמר — הוא נגזר בכל
    קריאה מאותו סדר, ולכן יש לו מקום אחד: כאן, לשני הקוראים (:func:`list_threads` ו-
    :func:`list_threads_for_notes`).
    """
    for number, row in enumerate(rows, start=1):
        row["number"] = number
    return rows


def list_threads(coll: Any, *, user_id: int, note_id: str) -> list[dict[str, Any]]:
    """כל השרשורים של פתק, **בלי התגובות**, ממוספרים לפי סדר היצירה (:func:`_numbered`)."""
    return _numbered(list(
        coll.find(thread_scope(user_id, note_id), {"comments": 0}).sort([("created_at", 1), ("_id", 1)])
    ))


def list_threads_for_notes(
    coll: Any, *, user_id: int, note_ids: Iterable[str]
) -> dict[str, list[dict[str, Any]]]:
    """תקצירי השרשורים של כמה פתקים, ממוספרים — **שאילתה אחת** לכל הרשימה, לא קריאה לכל פתק.

    בשביל רשימת הפתקים בוובאפ (לוח, קובץ, ריפו): כל פתק מגיע עם הבועות שלו. המספור זהה לזה
    של :func:`list_threads` — אותו מיון ``(created_at, _id)`` בתוך כל פתק, ואותו :func:`_numbered`.
    כל שורה נושאת רק את :data:`THREAD_SUMMARY_FIELDS` ואת ``_id``.

    תחומה למשתמש ולפתקים שהקורא העביר (``note_id`` מתוך רשימה שהוא קרא בשאילתה שתחומה
    למשתמש). פתק בלי שרשורים אינו במילון. כשל של המסד עולה לקורא, שמחליט מה "לא ידוע" אצלו.
    """
    ids = sorted({_canonical_note_id(nid) for nid in note_ids})
    if not ids:
        return {}
    rows = coll.find(
        {"user_id": int(user_id), "note_id": {"$in": ids}},
        {field: 1 for field in THREAD_SUMMARY_FIELDS},
    ).sort([("note_id", 1), ("created_at", 1), ("_id", 1)])
    by_note: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_note.setdefault(row["note_id"], []).append(row)
    for group in by_note.values():
        _numbered(group)
    return by_note


def threads_for_backup(
    coll: Any, *, user_id: int, note_ids: Iterable[str]
) -> dict[str, list[dict[str, Any]]]:
    """כל השרשורים **המלאים** של הפתקים שמיוצאים לגיבוי האישי — **שאילתה אחת** לכל הרשימה.

    כמו :func:`list_threads_for_notes`, אבל עם התגובות: הגיבוי צריך את כל מה שבשרשור. כל שורה עוברת
    :func:`thread_backup_record`, ולכן מה שיוצא נבנה מרשימת שדות מפורשת ולא מהמסמך כמו שהוא. פתק בלי שרשורים
    אינו במילון. כשל של המסד עולה לקורא.

    **המסד אינו ממיין.** סדר היצירה, ``(created_at, _id)`` כמו בכל קורא אחר כאן, נקבע כאן בזיכרון לכל פתק
    בנפרד (:func:`_creation_key`): ``NOTE_THREADS_BY_NOTE_INDEX`` מתחיל ב-``(user_id, note_id)`` ואין בו
    ``created_at``, ומיון במסד של המסמכים **המלאים** — עד :data:`MAX_THREAD_BODY_BYTES` לשרשור — היה מיון חוסם
    על כל השרשורים של המשתמש.
    אותה החלטה של ``_export_regular_files`` בגיבוי.
    """
    ids = sorted({_canonical_note_id(nid) for nid in note_ids})
    if not ids:
        return {}
    by_note: dict[str, list[Mapping[str, Any]]] = {}
    for row in coll.find({"user_id": int(user_id), "note_id": {"$in": ids}}):
        by_note.setdefault(row["note_id"], []).append(row)
    return {
        note_id: [thread_backup_record(row) for row in sorted(rows, key=_creation_key)]
        for note_id, rows in by_note.items()
    }


def _creation_key(row: Mapping[str, Any]) -> tuple[datetime, str]:
    """``(created_at, _id)`` של שרשור — סדר היצירה, כמו ה-``sort`` של :func:`list_threads`. ``str(ObjectId)``
    הוא hex באורך קבוע, ולכן הסדר שלו הוא סדר הבתים של המזהה — מה שהמסד היה ממיין לפיו."""
    created = row.get("created_at")
    when = as_utc(created) if isinstance(created, datetime) else datetime.min.replace(tzinfo=timezone.utc)
    return when, str(row.get("_id") or "")


#: השדות של תגובה שנכנסים לגיבוי. ``author`` של "התגובה נמחקה" חסר, וכך גם ``edited_at`` של תגובה שלא נערכה, ו-
#: :data:`BLOCKS_ON_USER_FIELD` של תגובה שלא סומנה.
_BACKUP_COMMENT_FIELDS = ("id", "author", "body", "created_at", "edited_at", "deleted_at", BLOCKS_ON_USER_FIELD)


def thread_backup_record(row: Mapping[str, Any]) -> dict[str, Any]:
    """שרשור כרשומת גיבוי — **בלי** ``user_id`` ו-``note_id``, ובלי השדות הנגזרים.

    ``user_id`` ו-``note_id`` אינם תקפים בחשבון שמשחזרים אליו: השרשור משויך מחדש לפי מקומו בתוך הפתק שבגיבוי.
    המונים, ``last_*`` ו-``revision`` אינם נשמרים כי :func:`restore_threads` מחשב אותם מחדש מהתגובות
    (:func:`_backup_thread_doc`). ה-``_id`` נשמר כ-``backup_id`` — **הזהות של השרשור**, ולא יעד: לפיו
    :func:`restore_threads` יודע ששרשור כבר שוחזר, ושחזור חוזר משלים רק את מה שחסר.

    **תגובה שאינה מילון זורקת** ``TypeError``, ולא מדולגת: המסמך נכתב רק במודול הזה, ולכן תגובה כזו היא נתון
    פגום, והגיבוי נכשל בקול — אותה מדיניות של ``_text_field`` בגיבוי. השמטה הייתה מייצרת גיבוי שחסרה בו תגובה,
    ומדווח כהצלחה.
    """
    comments = []
    for comment in row.get("comments") or []:
        if not isinstance(comment, Mapping):
            raise TypeError(
                f"thread {row.get('_id')!s} holds a comment of type {type(comment).__name__}, not a mapping"
            )
        comments.append({key: comment[key] for key in _BACKUP_COMMENT_FIELDS if comment.get(key) is not None})
    return {
        "backup_id": str(row.get("_id")) if row.get("_id") is not None else None,
        "status": row.get("status"),
        "resolved_by": row.get("resolved_by"),
        "resolved_at": row.get("resolved_at"),
        "created_at": row.get("created_at"),
        "comments": comments,
    }


def live_comment_count(row: Mapping[str, Any]) -> int:
    """כמה תגובות יש בשרשור **שהמשתמש רואה** — ``comment_count`` פחות "התגובה נמחקה".

    ``comment_count`` שבמסד סופר כל רשומה במערך, כולל "התגובה נמחקה" (:func:`is_deleted_comment`):
    ה-MCP מתכנן לפיו כמה תגובות לטעון ומה ייכנס בתשובה, ולכן הוא חייב להיות אורך המערך. הבועה
    מעל הפתק, לעומת זאת, מציגה את מה שנשאר — ולכן שרשור שכל מה שיש בו הוא "התגובה נמחקה" מציג
    0 (הכרעת המשתמש). ``deleted_count`` נכתב רק ב-:func:`delete_comment`, ומסמך שלא נמחקה בו
    תגובה מעולם אינו נושא אותו — כלומר אפס.
    """
    count = row.get("comment_count")
    deleted = row.get("deleted_count")
    count = count if isinstance(count, int) and not isinstance(count, bool) else 0
    deleted = deleted if isinstance(deleted, int) and not isinstance(deleted, bool) else 0
    return max(count - deleted, 0)


def awaits_user(row: Mapping[str, Any]) -> bool:
    """"מחכה לך" — הנקודה האדומה בעיצוב: שרשור פתוח שהתגובה האחרונה בו של סוכן.

    הצד השני של :func:`pending_for_agent`, שם — פתוח והאחרונה של המשתמש.
    """
    return row.get("status") == STATUS_OPEN and row.get("last_author_kind") == AUTHOR_AGENT


def blocked_on_user(row: Mapping[str, Any]) -> bool:
    """"עצר ומחכה לך" — דרגה מעל :func:`awaits_user`: השרשור מחכה לך, **והתגובה האחרונה בו מסומנת**
    (:data:`LAST_BLOCKS_ON_USER_FIELD`), כלומר העבודה של הסוכן נעצרה עד שתענה.

    המצב נגזר מהתגובה האחרונה, כמו :func:`awaits_user`, ולכן אין מה לכבות ידנית: תשובה של המשתמש, סגירה, תגובה של
    סוכן בלי סימון, או מחיקה שמשאירה תגובה אחרת אחרונה — כל אחת מהן מכבה אותו. ``True`` ממש, ולא כל ערך אמת: השדה
    נכתב רק במודול הזה, כבוליאני.
    """
    return awaits_user(row) and row.get(LAST_BLOCKS_ON_USER_FIELD) is True


def threads_signal(rows: Iterable[Mapping[str, Any]]) -> int:
    """**סימן השינוי** של השרשורים של פתק אחד — סכום הגרסאות שלהם (:func:`thread_revision`).

    כל כתיבה כאן מעלה גרסה באחת, שרשור חדש נכנס בגרסה 1, ושרשור יורד רק עם הפתק — ולכן הסכום **רק עולה**, וכל כתיבה
    בשרשורים של הפתק משנה אותו. ``rows`` הם שרשורים של פתק אחד, כל אחד עם ``revision`` (או בלעדיו — מסמך מלפני
    השדה, שנספר כאפס). **מקום אחד לכלל** (R6): הדגימה (:func:`note_thread_signals`) ותשובות הוובאפ שנושאות תקצירים
    עוברות כאן, כדי שהסימן שהדפדפן שומר עם הבועות וזה שהדגימה מביאה יהיו אותו מספר.
    """
    return sum(thread_revision(row) for row in rows)


def note_thread_signals(coll: Any, *, user_id: int, note_ids: Iterable[str]) -> dict[str, int]:
    """סימן השינוי (:func:`threads_signal`) של כל פתק ברשימה — **שאילתה אחת, שנענית מהאינדקס בלבד**.

    בשביל הדגימה של הוובאפ (``?versions=1``), שרצה כל כמה שניות בכל לשונית: ההיטלה היא ``note_id`` ו-``revision``
    בלבד, בלי ``_id``, ושניהם במפתח של :data:`NOTE_THREADS_BY_NOTE_INDEX` — ולכן השאילתה אינה קוראת אף מסמך שרשור,
    שיכול להגיע ל-:data:`MAX_THREAD_BODY_BYTES` (``work-disproportionate-to-answer``; נמדד מול mongod 8.0.4, וב-
    ``tests/test_note_threads_mongo.py``). מסמך בלי ``revision`` חוזר מהאינדקס עם ``None``, ו-:func:`thread_revision`
    סופר אותו כאפס.

    תחומה למשתמש ולפתקים שהקורא העביר. פתק בלי שרשורים אינו במילון — הסימן שלו 0 (סכום ריק). כשל של המסד עולה
    לקורא, שמחליט מה "לא ידוע" אצלו.
    """
    ids = sorted({_canonical_note_id(nid) for nid in note_ids})
    if not ids:
        return {}
    by_note: dict[str, list[Mapping[str, Any]]] = {}
    for row in coll.find({"user_id": int(user_id), "note_id": {"$in": ids}},
                         {"_id": 0, "note_id": 1, _REVISION_FIELD: 1}):
        by_note.setdefault(row["note_id"], []).append(row)
    return {note_id: threads_signal(rows) for note_id, rows in by_note.items()}


def comments_by_ref(
    coll: Any, *, user_id: int, refs: Iterable[tuple[Any, Any]]
) -> dict[tuple[str, str], dict[str, Any]]:
    """התגובות שמבוקשות לפי ``(thread_id, comment_id)`` — **שאילתה אחת** לכל הרשימה.

    בשביל שולח הפוש: אירוע ``note_comment`` נושא מזהים בלבד, והגוף נקרא טרי בזמן השליחה.
    הסינון של התגובות קורה **במסד** — ``$filter`` ב-``$project`` שצמוד ל-``$match`` — ולכן רק
    התגובות שנשאלו יוצאות ממנו, ולא השרשור כולו (עד :data:`MAX_THREAD_BODY_BYTES`). כל תגובה
    חוזרת עם ``note_id`` של השרשור שלה, כדי שהקורא יוודא שהיא שייכת לפתק שהאירוע מתאר.

    תחומה למשתמש. זוג עם מזהה פגום מדולג, וזוג שלא נמצא (שרשור שנמחק, משתמש אחר) אינו
    במילון. כשל של המסד עולה לקורא.

    **מזהה תגובה נבדק לצורתו לפני שהוא נכנס לביטוי**, כמו מזהה שרשור: הוא יושב במערך ליטרלי
    בתוך ``$in`` של אגרגציה, ושם מחרוזת שמתחילה ב-``$`` היא נתיב שדה ולא ערך. מזהה תגובה הוא
    ``str(ObjectId())`` (:func:`_new_comment`), ולכן הצורה ידועה.
    """
    wanted: set[tuple[str, str]] = set()
    oids: dict[str, Any] = {}
    for thread_id, comment_id in refs:
        oid = _thread_oid(thread_id)
        clean_comment_id = _hex_id(comment_id)
        if oid is None or clean_comment_id is None:
            continue
        oids[str(oid)] = oid
        wanted.add((str(oid), clean_comment_id))
    if not wanted:
        return {}
    comment_ids = sorted({comment_id for _tid, comment_id in wanted})
    rows = coll.aggregate([
        {"$match": {"user_id": int(user_id), "_id": {"$in": list(oids.values())}}},
        {"$project": {
            "note_id": 1,
            "comments": {"$filter": {
                "input": "$comments", "as": "c", "cond": {"$in": ["$$c.id", comment_ids]},
            }},
        }},
    ])
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        thread_id = str(row["_id"])
        for comment in row.get("comments") or []:
            comment_id = comment.get("id") if isinstance(comment, Mapping) else None
            if not isinstance(comment_id, str):
                continue
            key = (thread_id, comment_id)
            if key in wanted:
                found[key] = {**comment, "note_id": row.get("note_id")}
    return found


def load_comments(
    coll: Any, *, user_id: int, note_id: str, thread_ids: Iterable[Any], tail: int | None = None
) -> dict[str, list[dict[str, Any]]]:
    """התגובות של השרשורים המבוקשים, לפי מזהה — כולן (``tail=None``), או ``tail`` האחרונות.

    ``tail`` נחתך **במסד** (``$slice``) ולא בפייתון: השרשורים שלא מוצגים במלואם אינם יוצאים
    מהמסד במלואם. ההיטלה כוללת שדה אחד נוסף, ולכן היא היטלת הכללה ואין שדות אחרים שנגררים
    (נמדד מול mongod 8.0: ``$slice`` לבדו מחזיר את כל שאר השדות).
    """
    if tail is not None and (isinstance(tail, bool) or not isinstance(tail, int) or tail < 1):
        raise ValueError("tail must be a positive int or None")
    oids = [oid for oid in (_thread_oid(tid) for tid in thread_ids) if oid is not None]
    if not oids:
        return {}
    comments: Any = {"$slice": -tail} if tail is not None else 1
    rows = coll.find({**thread_scope(user_id, note_id), "_id": {"$in": oids}},
                     {"comments": comments, "comment_count": 1})
    return {str(row["_id"]): list(row.get("comments") or []) for row in rows}


def load_thread(coll: Any, *, user_id: int, note_id: str, thread_id: Any) -> dict[str, Any] | None:
    """שרשור אחד עם כל התגובות שלו — **מקריאה אחת** — או ``None`` כשאינו, או כשהמזהה פגום.

    בשביל החלונית בוובאפ: המצב, התגובות והגרסה (:func:`thread_revision`) מגיעים מאותו מסמך
    באותו רגע, ולכן הגרסה מתארת בדיוק את התגובות שהחלונית מציגה — וזה מה שההתאמה שאחרי כתיבה
    נשענת עליה. גרסה מקריאה אחת ותגובות מקריאה אחרת היו יכולות לתאר שני רגעים שונים. מסמך שלם
    ולא היטלה: החלונית צריכה את כולו, והוא חסום ב-:data:`MAX_THREAD_BODY_BYTES`.
    """
    oid = _thread_oid(thread_id)
    if oid is None:
        return None
    return coll.find_one({**thread_scope(user_id, note_id), "_id": oid})


def display_order(rows: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """הסדר שבו שרשורים מוצגים: הפתוחים קודם, ובכל קבוצה — הפעילות האחרונה קודם.

    "הפתוחים למעלה, אלה שנפתרו מקופלים למטה" (האפיון). שוויון ב-``last_at`` נשבר לפי
    ``number`` יורד, כך שהסדר קבוע.
    """
    def key(row: Mapping[str, Any]) -> tuple:
        last_at = row.get("last_at")
        # שרשור בלי ``last_at`` שמיש (לא נכתב כאן) יורד לסוף הקבוצה שלו.
        when = as_utc(last_at).timestamp() if isinstance(last_at, datetime) else float("-inf")
        number = row.get("number")
        return (row.get("status") != STATUS_OPEN, -when, -(number if isinstance(number, int) else 0))

    return sorted(rows, key=key)


def open_thread_counts(coll: Any, *, user_id: int, note_ids: Iterable[str]) -> dict[str, int]:
    """כמה שרשורים פתוחים יש על כל פתק — **שאילתה אחת** לכל הרשימה, לא קריאה לכל פתק.

    פתק בלי שרשור פתוח אינו במילון (הקורא מפרש היעדר כאפס). כשל של המסד עולה לקורא, שמחליט
    מה "לא ידוע" אצלו.
    """
    ids = sorted({_canonical_note_id(nid) for nid in note_ids})
    if not ids:
        return {}
    rows = coll.aggregate([
        {"$match": {"user_id": int(user_id), "status": STATUS_OPEN, "note_id": {"$in": ids}}},
        {"$group": {"_id": "$note_id", "n": {"$sum": 1}}},
    ])
    return {str(row["_id"]): int(row.get("n") or 0) for row in rows}


def pending_for_agent(coll: Any, *, user_id: int) -> list[dict[str, Any]]:
    """השרשורים שממתינים לסוכן: פתוחים, והתגובה האחרונה בהם של המשתמש — החדש ביותר קודם.

    זה מכסה גם תשובה של המשתמש לסוכן וגם שרשור חדש שהמשתמש פתח. שרשור שסוכן ענה בו
    אחרון אינו כאן, אחרת שורת הפריימר הייתה ממשיכה להציק אחרי שטיפלו בו. השאילתה נשענת
    על :data:`NOTE_THREADS_PENDING_INDEX`, וההיטלה מחזירה רק את הפתק והזמן.
    """
    rows = coll.find(
        {"user_id": int(user_id), "status": STATUS_OPEN, "last_author_kind": AUTHOR_USER},
        {"note_id": 1, "last_at": 1},
    ).sort([("last_at", -1), ("_id", -1)])
    return [{"note_id": row.get("note_id"), "last_at": row.get("last_at")} for row in rows]


# -- חיפוש ---------------------------------------------------------------------

#: הנציג של כל פתק, כפי שהוא יוצא מ-``$top`` ב-:func:`comment_search_pipeline` — מערך, בסדר הזה —
#: והשם שכל איבר מקבל ב-:func:`search_comments`. מקום אחד לשניהם, כדי שהסדר לא ייפרד מהשמות.
_TOP_OUTPUT: tuple[tuple[str, str], ...] = (
    ("thread_id", "$_id"),
    ("status", "$status"),
    ("snippet", "$hit.text"),
    ("snippet_cut_start", "$hit.cut_start"),
    ("snippet_cut_end", "$hit.cut_end"),
)


def comment_search_pipeline(user_id: int, needle: str) -> list[dict[str, Any]]:
    """הצינור שמחפש בתגובות של משתמש — **בנוי כאן, ונבדק כפי שנשלח** (:func:`search_comments`).

    **כללי ההתאמה הם של גוף הפתק** (``sticky_notes_target.note_search_filter``, ענף ``content``):
    דפוס ליטרלי (``re.escape``), בלי רישיות (``i``), בלי נרמול ניקוד. גוף תגובה נשמר בדיוק כפי
    שנשלח (:func:`comment_body_error`), כמו גוף פתק, ולכן ``needle`` הוא מחט **התוכן** — השאילתה
    אחרי ``strip`` בלבד — ולא מחט השם הקנונית. כלל שונה בגוף ובתגובות היה שני חיפושים שמתחזים
    לאחד. מחרוזת ריקה, או כזו שאי אפשר להפוך ל-``$regex`` (``note_search_needle_error``), מעלה
    ``ValueError`` — שגיאת קורא, כמו בפילטר של הפתקים.

    השלבים, וסדרם אינו קוסמטי:

    1. ``$match`` — ``user_id`` ורג'קס על ``comments.body``. אין אינדקס שעוזר לרג'קס על גוף, ולכן
       השרשורים של המשתמש נסרקים (דרך תחילית ``user_id`` של האינדקסים כאן).
    2. ``$project`` **צמוד ל-** ``$match``: בוחר בכל שרשור את התגובה התואמת **החדשה ביותר לפי
       ``created_at``** (ובשוויון — המאוחרת בסדר השרשור), מחשב ממנה את הקטע — ו**הגופים יורדים
       כאן**. ``$reduce`` על ``created_at`` ולא ``$last`` של המערך: לאוסף שני כותבים, הוובאפ וה-MCP,
       וכל אחד חותם ``created_at`` מהשעון שלו, כך שסדר ה-``$push`` יכול להיפרד מסדר הזמנים — ואז
       ``$last`` היה בוחר תגובה ישנה יותר, בניגוד להכרעה "התגובה התואמת החדשה ביותר", שגם הבחירה בין
       השרשורים (שלב 4) נעשית לפיה. היטלת הכללה: רק המזהה, ``note_id``, הסטטוס והקטע ממשיכים,
       ולכן גופי התגובות אינם מגיעים לפייתון ואינם נכנסים לקיבוץ (שגיאה 292, ו-
       ``amir-bug-patterns`` ``BY-STACK/mongodb.md`` דפוס 5).
    3. ``$match`` שני, על הקטע: שרשור שה-``$filter`` לא מצא בו תגובה — ה-``$match`` הראשון תופס
       ``comments.body`` גם כשהוא בצורה שהביטוי אינו קורא — אינו פגיעה.
    4. ``$group`` לפי פתק עם המצבר ``$top``: **פתק אחד, נציג אחד**. הנציג הוא התגובה התואמת
       החדשה ביותר מכל השרשורים של הפתק (הכרעת המשתמש), ו-``_id`` של השרשור שובר שוויון, כך
       שהבחירה קבועה בין קריאות (``unsorted-representative``). **``$top`` ולא ``$sort`` ואחריו
       ``$first``**: ``$sort`` לפני הקיבוץ הוא מיון חוסם של **כל** השרשורים התואמים בכל
       ההיסטוריה של המשתמש — שאין לו תקרה — ובתקרת המיון בזיכרון של Atlas Flex (32MB) הוא היה
       נופל, והחיפוש היה חוזר בלי התגובות. ``$top`` בוחר את הנציג בתוך הקיבוץ, לפי ``sortBy``, בלי
       שלב מיון — ומה שהקיבוץ מחזיק הוא נציג לכל פתק
       (https://www.mongodb.com/docs/manual/reference/operator/aggregation/top/). ``output`` הוא
       מערך, בצורה של הדוגמאות בעמוד ההוא; :func:`search_comments` מפרק אותו.

    **"התגובה נמחקה" אינה מפילה את החיפוש.** תגובה שנמחקה כשהייתה היחידה בשרשור נשארת במערך בלי
    ``body`` (:func:`is_deleted_comment`), ו-``$regexMatch`` ו-``$regexFind`` דורשים מחרוזת. לכן
    הגוף עובר ``$type`` ולא ``$ifNull``: ``$type`` מחליף גם ``null``, גם שדה חסר וגם ערך שאינו
    מחרוזת במחרוזת ריקה, שאינה תואמת אף מחט. בלי ההגנה, תגובה מחוקה אחת בשרשור שיש בו התאמה
    הייתה מפילה את כל החיפוש של המשתמש.

    **הקטע: המיקום והחיתוך באותה יחידה, ובאותו כלל רישיות.** המיקום הוא ``idx`` של
    ``$regexFind`` — אינדקס **תווים** (נקודות קוד), לא בייטים
    (https://www.mongodb.com/docs/manual/reference/operator/aggregation/regexFind/, ונמדד ב-
    ``amir-bug-patterns`` H6) — והחיתוך ``$substrCP``, באותה יחידה. ``$regexFind`` מקבל אותו דפוס
    ואותה אפשרות ``i`` של ההתאמה, ולכן הוא מוצא את ההתאמה שבגללה התגובה נבחרה, ולא קטע שהמילה
    אינה בו. הקטע מתחיל עד :data:`COMMENT_SNIPPET_LEAD_CHARS` תווים לפני ההתאמה, ואורכו
    :data:`COMMENT_SNIPPET_CHARS`; כשההתאמה ארוכה, ההקשר שלפניה מתקצר, כך שההתאמה כולה בתוך הקטע
    כל עוד היא נכנסת באורכו. התאמה ארוכה מהקטע — הקטע מתחיל בה ומחזיק את תחילתה.
    ``snippet_cut_start`` ו-``snippet_cut_end`` אומרים אם הקטע נחתך בתחילתו או בסופו. **ההדגשה
    בתוך הקטע נעשית בלקוח**, כמו בתצוגה המקדימה של הגוף: לא עובר שום היסט בין השרת, מונגו ו-JS.

    **הקטע של חיפוש הקבצים** (``services/search_excerpt.py``) לא משותף, כי החוזה אחר: הוא נבנה סביב
    ההתאמה משורות של הקובץ, ובקובץ Markdown מיחידות של המסמך, וכשהוא ארוך הוא מצטמצם בשורות שלמות ולא בחלון
    של תווים — חוץ משורה ארוכה מאוד, שנחתכת סביב ההתאמה. גם שם, כמו כאן, השרת לא שולח היסטים אלא מה לסמן. עד
    דצמבר 2026 הוא היה חלון קבוע עם טווח הדגשה מהשרת.
    """
    if not isinstance(needle, str) or not needle:
        raise ValueError("comment_search_pipeline: the needle must be a non-empty string")
    if note_search_needle_error(needle):
        raise ValueError(
            "comment_search_pipeline: a needle that cannot become a $regex reached the builder "
            "(check it with note_search_needle_error first)"
        )
    pattern = re.escape(needle)
    width = COMMENT_SNIPPET_CHARS
    lead = COMMENT_SNIPPET_LEAD_CHARS

    def as_text(expr: Any) -> dict[str, Any]:
        # מחרוזת, או ריקה — לכל דבר אחר: חסר, ``null`` ("התגובה נמחקה"), או ערך שאינו מחרוזת.
        return {"$cond": [{"$eq": [{"$type": expr}, "string"]}, expr, ""]}

    comments = {"$cond": [{"$isArray": "$comments"}, "$comments", []]}
    matching = {"$filter": {
        "input": comments,
        "as": "c",
        "cond": {"$regexMatch": {"input": as_text("$$c.body"), "regex": pattern, "options": "i"}},
    }}
    # ``start`` = max(0, idx − min(lead, max(0, width − אורך ההתאמה))): ההקשר שלפני ההתאמה מתקצר
    # כשההתאמה ארוכה, ולכן ``start + width >= idx + אורך ההתאמה`` כל עוד ההתאמה נכנסת ב-``width``.
    start = {"$max": [0, {"$subtract": ["$$idx", {"$min": [
        lead, {"$max": [0, {"$subtract": [width, "$$match_len"]}]},
    ]}]}]}
    snippet = {"$let": {
        "vars": {"found": {"$regexFind": {"input": "$$body", "regex": pattern, "options": "i"}}},
        "in": {"$let": {
            "vars": {
                "idx": {"$ifNull": ["$$found.idx", 0]},
                "match_len": {"$strLenCP": {"$ifNull": ["$$found.match", ""]}},
            },
            "in": {"$let": {
                "vars": {"start": start},
                "in": {
                    "text": {"$substrCP": ["$$body", "$$start", width]},
                    "cut_start": {"$gt": ["$$start", 0]},
                    "cut_end": {"$lt": [{"$add": ["$$start", width]}, {"$strLenCP": "$$body"}]},
                },
            }},
        }},
    }}
    # התגובה התואמת החדשה ביותר לפי ``created_at``; ``$gte`` — בשוויון, המאוחרת בסדר השרשור.
    newest = {"$reduce": {
        "input": "$$matches",
        "initialValue": None,
        "in": {"$cond": [
            {"$or": [{"$eq": ["$$value", None]}, {"$gte": ["$$this.created_at", "$$value.created_at"]}]},
            "$$this",
            "$$value",
        ]},
    }}
    hit = {"$let": {
        "vars": {"matches": matching},
        "in": {"$cond": [
            {"$gt": [{"$size": "$$matches"}, 0]},
            {"$let": {
                "vars": {"chosen": newest},
                "in": {"$let": {
                    "vars": {"body": as_text("$$chosen.body")},
                    "in": {"$mergeObjects": [{"comment_at": "$$chosen.created_at"}, snippet]},
                }},
            }},
            None,
        ]},
    }}
    return [
        {"$match": {"user_id": int(user_id), "comments.body": {"$regex": pattern, "$options": "i"}}},
        {"$project": {"_id": 1, "note_id": 1, "status": 1, "hit": hit}},
        {"$match": {"hit": {"$ne": None}}},
        {"$group": {
            "_id": "$note_id",
            "top": {"$top": {
                "sortBy": {"hit.comment_at": -1, "_id": -1},
                "output": [expr for _name, expr in _TOP_OUTPUT],
            }},
        }},
    ]


def search_comments(coll: Any, *, user_id: int, needle: str) -> dict[str, dict[str, Any]]:
    """הפתקים של המשתמש שיש להם תגובה שתואמת ל-``needle`` — ``note_id`` ← הפגיעה בשרשור.

    **לב החיפוש בתגובות, לשני הצרכנים**: החיפוש בוובאפ (``webapp/sticky_notes_api.search_notes``)
    ו-``codekeeper_search_notes`` (``ProductionBackend.search_notes``) קוראים לכאן, ואז מעבירים את
    המזהים לפילטר המשותף של הפתקים (``note_search_filter``, ``comment_note_ids``). ההצלבה עם אוסף
    הפתקים קורית שם, ולכן שרשור יתום (הפתק נמחק), פתק בארכיון כשהארכיון לא נכלל, ופתק בצבע אחר
    אינם תופסים מקום בתקרה של החיפוש — והתקרה נספרת על פתקים ולא על תגובות.

    לכל פתק פגיעה אחת (הנציג — :func:`comment_search_pipeline`): ``thread_id`` (מזהה השרשור, כמו
    ``str(ObjectId)``), ``status`` (:data:`STATUS_OPEN` או :data:`STATUS_RESOLVED`, ו-``None`` על ערך
    שלא נכתב כאן — שרשורים סגורים נכללים, כי החלטה נרשמת הרבה פעמים דווקא בשרשור שנסגר), ``snippet`` (הקטע מהתגובה, עד
    :data:`COMMENT_SNIPPET_CHARS` תווים), ``snippet_cut_start`` ו-``snippet_cut_end``.

    **תחומה למשתמש בלבד** — :func:`pending_for_agent` היא התקדים. ההרשאה של פתק ריפו חלה על
    התוצאה, אצל הקורא (ראו בראש המודול). שורה ש-``note_id`` שלה אינו בצורה הקנונית מדולגת: היא לא
    נכתבה כאן, ואף פתק לא יימצא לפיה. כשל של המסד עולה לקורא, שמחליט מה "לא ידוע" אצלו.
    """
    rows = coll.aggregate(comment_search_pipeline(user_id, needle))
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        note_id = row.get("_id")
        top = row.get("top")
        if not is_canonical_note_id(note_id) or not isinstance(top, list) or len(top) != len(_TOP_OUTPUT):
            continue
        hit = dict(zip((name for name, _expr in _TOP_OUTPUT), top))
        snippet = hit["snippet"]
        if not isinstance(snippet, str):
            continue
        status = hit["status"]
        found[note_id] = {
            "thread_id": str(hit["thread_id"]),
            # סטטוס שאינו מוכר (לא נכתב כאן) — ``None``, "לא ידוע", ולא ניחוש של "פתוח".
            "status": status if status in _STATUSES else None,
            "snippet": snippet,
            "snippet_cut_start": hit["snippet_cut_start"] is True,
            "snippet_cut_end": hit["snippet_cut_end"] is True,
        }
    return found


# -- התראה ---------------------------------------------------------------------


def note_comment_push_event(
    *,
    user_id: int,
    note_id: str,
    thread_id: str,
    comment_id: str,
    author: Mapping[str, Any],
    target_ref: Mapping[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    """בקשת התראה על תגובת סוכן, לאוסף ``push_events`` — **רק אחרי כתיבה שהצליחה**.

    השליחה נעשית בוובאפ (שולח יחיד תחת ``flock``, עם מפתחות ה-VAPID); כאן נבנית הבקשה בלבד.
    האירוע נושא מזהים: הפתק, השרשור, התגובה, היעד של הפתק (``note_target_ref``) והכותב.
    כותרת הפתק ושם הלוח נקראים טריים בזמן השליחה, ולא מועתקים לכאן.

    תגובה של המשתמש אינה שולחת לו התראה — הקורא שולח אירוע רק על תגובת סוכן, וזה נאכף כאן.
    """
    clean_author = {key: author.get(key) for key in _AUTHOR_FIELDS}
    if clean_author["kind"] != AUTHOR_AGENT:
        raise ValueError("only an agent's comment notifies the user")
    event: dict[str, Any] = {
        "user_id": int(user_id),
        "kind": NOTE_COMMENT_PUSH_KIND,
        "note_id": _canonical_note_id(note_id),
        "thread_id": str(thread_id),
        "comment_id": str(comment_id),
    }
    for key in _PUSH_TARGET_FIELDS:
        value = target_ref.get(key)
        if isinstance(value, str) and value:
            event[key] = value
    event.update(author=clean_author, created_at=_now(now), needs_push=True)
    return event


# -- אינדקסים -------------------------------------------------------------------


def note_threads_indexes() -> list[dict[str, Any]]:
    """הגדרות האינדקסים, בצורה ש-``safe_create_index`` מקבלת.

    ``DatabaseManager._create_indexes`` מצהיר עליהם בכל עלייה, בשני השירותים — שניהם כותבים
    לאוסף. אינדקסי ביצועים בלבד: בלי ``unique``, בלי TTL ובלי פילטר חלקי, ולכן כשל ביצירה
    הוא איטיות ולא שינוי התנהגות. אינדקס שהוחלף מופל שם, אחרי שזה שמחליף אותו קיים
    (:data:`NOTE_THREADS_RETIRED_INDEXES`).
    """
    return [
        {
            # קריאת השרשורים של פתק (get_note), הספירה לרשימה הרזה, והמחיקה עם הפתק — בתחילית ``(user_id, note_id)``;
            # וסימן השינוי של הדגימה (:func:`note_thread_signals`) — מהאינדקס בלבד, בזכות ``revision`` שבמפתח.
            "keys": [("user_id", 1), ("note_id", 1), (_REVISION_FIELD, 1)],
            "name": NOTE_THREADS_BY_NOTE_INDEX,
        },
        {
            # שורת הפריימר: פתוחים שהתגובה האחרונה בהם של המשתמש.
            "keys": [("user_id", 1), ("status", 1), ("last_author_kind", 1)],
            "name": NOTE_THREADS_PENDING_INDEX,
        },
    ]
