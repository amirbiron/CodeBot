"""
Personal Backup Service – ייצוא ושחזור גיבוי אישי מלא.
"""
import json
import logging
import time
import zipfile
from datetime import datetime, timezone

from io import BytesIO
from typing import Any, Callable, Dict, List, Optional, Set

from drive_owner import WEBAPP as DRIVE_OWNER_WEBAPP
from file_dates import parse_backup_time
from note_boards import MAX_BOARDS_PER_USER
from services.backup_retention import KEEP_PREFS_KEY, is_valid_keep

logger = logging.getLogger(__name__)

# ---- Observability (fail-open) ----
try:
    from observability import emit_event
except Exception:

    def emit_event(event: str, severity: str = "info", **fields):
        return None


try:
    from pymongo.errors import DuplicateKeyError, PyMongoError
except Exception:  # pragma: no cover - סביבת stub בלי pymongo

    class PyMongoError(Exception):  # type: ignore[no-redef]
        """אף פעם לא נזרקת — בלי pymongo אין כשל מסד לתפוס."""

    class DuplicateKeyError(PyMongoError):  # type: ignore[no-redef]
        """אף פעם לא נזרקת — בלי pymongo אין אינדקס ייחודי."""


#: הסימון שרשומת פתק בגיבוי נושאת כשהקובץ שלה הוא קובץ **גדול** (``large_files``) — ``file_source`` שלה.
#: פתק על קובץ רגיל אינו נושא את השדה. אותו ערך של ``source`` בפריטי אוסף (``collections_manager``).
FILE_SOURCE_LARGE = "large"
FILE_SOURCE_REGULAR = "regular"


# גרסת פורמט הגיבוי — מאפשר לזהות שינויים עתידיים במבנה
BACKUP_FORMAT_VERSION = 1

# גודל מקסימלי של ZIP לשחזור (100MB דחוס)
MAX_RESTORE_ZIP_SIZE = 100 * 1024 * 1024

# גודל מקסימלי של תוכן לא-דחוס (500MB) — הגנה מפני zip bombs
MAX_UNCOMPRESSED_SIZE = 500 * 1024 * 1024

# גודל מקסימלי לקובץ בודד לא-דחוס (50MB)
MAX_SINGLE_FILE_SIZE = 50 * 1024 * 1024

# מגבלות ייצוא כדי להימנע מ-OOM
BOOKMARKS_EXPORT_LIMIT = 5000
STICKY_NOTES_EXPORT_LIMIT = 5000
#: כל הלוחות שמשתמש יכול להחזיק — ``note_boards.MAX_BOARDS_PER_USER``, ולא עותק מוקלד שלו.
BOARDS_EXPORT_LIMIT = MAX_BOARDS_PER_USER

# שדות מותריים לשחזור ב-user_preferences (allowlist)
USER_PREFERENCES_ALLOWLIST = {
    # אותם שדות כמו ``allowed_fields`` ב-``api_update_attention_settings`` (``webapp/routes/settings_routes.py``).
    # ``stale_days`` ו-``show_stale_files`` הוסרו משם בנובמבר 2026, ולכן גם גיבוי ישן שמכיל אותם לא משחזר אותם.
    "attention_settings": {
        "enabled",
        "max_items_per_group",
        "show_missing_description",
        "show_missing_tags",
    }
}


class BackupNotRestorable(ValueError):
    """הגיבוי שנבנה גדול מכפי ש-``restore_user_data`` מקבל — ולכן הוא אינו גיבוי.

    הייצוא בודק את אותן שלוש תקרות שהשחזור בודק (``MAX_RESTORE_ZIP_SIZE``, ``MAX_UNCOMPRESSED_SIZE``,
    ``MAX_SINGLE_FILE_SIZE``), באותו כיוון, ונכשל בקול: גיבוי שמדווח כהצלחה ונדחה כולו בשחזור הוא הכשל הגרוע מכולם —
    המשתמש סומך עליו. הקוראים (``backup_api``, ``backup_scheduler``) מדווחים חריגה מהייצוא ככשל. ההודעה נושאת גדלים
    ושם של קובץ מטא-דאטה בלבד — לא שם של קובץ של המשתמש, שמגיע ללוג.
    """


class BackupReadFailed(RuntimeError):
    """קריאה של חלק מהגיבוי נכשלה, ולכן אין גיבוי.

    נזרקת כשהמקור מדווח כשל בערך החזרה ולא בחריגה (``CollectionsManager``, ``BookmarksManager``), או כשאין מסד לקרוא ממנו. חריגה של המסד עצמו עולה כמו שהיא. ההודעה אומרת איזה חלק, בלי תוכן של המשתמש.
    """


def _check_restorable_members(zf: zipfile.ZipFile) -> None:
    """כל קובץ בארכיון עד ``MAX_SINGLE_FILE_SIZE`` והסך עד ``MAX_UNCOMPRESSED_SIZE`` — בדיוק מה ש-``restore_user_data``
    בודק לפי ה-header, באותו אי-שוויון. הקובץ שבסיכון בפועל הוא ``metadata/sticky_notes.json`` עם שרשורי התגובות:
    קובץ של המשתמש יושב במסמך אחד במסד, כלומר עד 16MB."""
    total = 0
    for info in zf.infolist():
        if info.file_size > MAX_SINGLE_FILE_SIZE:
            name = info.filename if info.filename.startswith("metadata/") else "a user file"
            raise BackupNotRestorable(
                f"{name} is {info.file_size} bytes; restore accepts at most {MAX_SINGLE_FILE_SIZE} per member"
            )
        total += info.file_size
    if total > MAX_UNCOMPRESSED_SIZE:
        raise BackupNotRestorable(
            f"backup is {total} bytes uncompressed; restore accepts at most {MAX_UNCOMPRESSED_SIZE}"
        )


class PersonalBackupService:
    """מנגנון ייצוא ושחזור גיבוי אישי."""

    def __init__(self, db_manager):
        """
        Args:
            db_manager: מופע של DatabaseManager (database/manager.py)
        """
        self.db = db_manager

    # ================================================================
    #  ייצוא
    # ================================================================
    def export_user_data(self, user_id: int) -> BytesIO:
        """
        יוצר קובץ ZIP עם כל המידע של המשתמש.

        **או הכול, או חריגה.** כשל בקריאה של כל חלק — קבצים, אוספים, סימניות, לוחות, פתקים, שרשורים או העדפות — עולה לקורא: ההורדה מחזירה שגיאה, והגיבוי המתוזמן לדיסק או ל-Drive נרשם כנכשל. גיבוי חסר שמדווח כהצלחה גרוע מגיבוי שנכשל, כי אחרי כל גיבוי שהצליח רץ ניקוי: גיבויים חסרים היו דוחקים בהדרגה את השלמים. עד דצמבר 2026 כשל באוספים, בסימניות, בלוחות, בפתקים או בהעדפות החזיר חלק ריק, והגיבוי דווח כהצלחה.

        Returns:
            BytesIO buffer מוכן לשליחה כ-response
        """
        buffer = BytesIO()

        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            # 1) קבצי קוד רגילים + מטאדאטה
            files_meta = self._export_regular_files(zf, user_id)

            # 2) קבצים גדולים + מטאדאטה
            large_files_meta = self._export_large_files(zf, user_id)

            # 3) מטאדאטה מלאה של כל הקבצים (כולל tags, favorites, pinned)
            all_meta = {"regular_files": files_meta, "large_files": large_files_meta}
            zf.writestr("metadata/files.json", _to_json(all_meta))

            # 4) אוספים
            collections_data = self._export_collections(user_id)
            zf.writestr("metadata/collections.json", _to_json(collections_data))

            # 5) סימניות
            bookmarks_data = self._export_bookmarks(user_id)
            zf.writestr("metadata/bookmarks.json", _to_json(bookmarks_data))

            # 5.5) לוחות פתקים — לפני הפתקיות, כדי לשמור על סדר אב-לפני-בנים
            boards_data = self._export_note_boards(user_id)
            zf.writestr("metadata/note_boards.json", _to_json(boards_data))

            # 6) פתקיות
            notes_data = self._export_sticky_notes(user_id)
            zf.writestr("metadata/sticky_notes.json", _to_json(notes_data))

            # 7) העדפות משתמש
            prefs_data = self._export_preferences(user_id)
            zf.writestr("metadata/preferences.json", _to_json(prefs_data))

            # 8) העדפות Drive
            drive_data = self._export_drive_prefs(user_id)
            zf.writestr("metadata/drive_prefs.json", _to_json(drive_data))

            # 9) מטאדאטה של הגיבוי עצמו
            backup_info = {
                "version": BACKUP_FORMAT_VERSION,
                "user_id": user_id,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "files_count": len(files_meta),
                "large_files_count": len(large_files_meta),
                "collections_count": len(collections_data.get("collections", [])),
                "bookmarks_count": len(bookmarks_data),
                "notes_count": len(notes_data),
                "note_threads_count": sum(len(note.get("threads") or []) for note in notes_data),
                "boards_count": len(boards_data),
            }
            zf.writestr("backup_info.json", _to_json(backup_info))
            _check_restorable_members(zf)

        if buffer.getbuffer().nbytes > MAX_RESTORE_ZIP_SIZE:
            raise BackupNotRestorable(
                f"backup ZIP is {buffer.getbuffer().nbytes} bytes; restore accepts at most {MAX_RESTORE_ZIP_SIZE}"
            )
        buffer.seek(0)
        emit_event(
            "personal_backup_export",
            user_id=user_id,
            files_count=len(files_meta),
            large_files_count=len(large_files_meta),
        )
        return buffer

    def _source_db(self) -> Any:
        """המסד שהייצוא קורא ממנו ישירות. בלי מסד אין גיבוי (``BackupReadFailed``) — לא חלק ריק."""
        raw_db = getattr(self.db, "db", None)
        if raw_db is None:
            raise BackupReadFailed("no database to read the backup from")
        return raw_db

    def _export_regular_files(self, zf: zipfile.ZipFile, user_id: int) -> List[Dict]:
        """מייצא את כל קבצי הקוד — הגרסה האחרונה של כל קובץ, תוכן + מטאדאטה.

        המסמכים מגיעים מ-``iter_latest_active_snippets`` אחד-אחד, וכל קובץ נכתב ל-ZIP לפני שהבא נקרא: בזיכרון נשאר ה-ZIP הדחוס ורשימת המטא-דאטה, ולא כל הקוד של המשתמש בבת אחת. בלי מיון במסד ובלי תקרת כמות — ראו שם.

        **ערוץ הכשל: זריקה.** כשל בשליפה או בכתיבה ל-ZIP עולה ל-``export_user_data`` ומשם לקורא, שמדווח כשל: ההורדה מחזירה שגיאה, והגיבוי המתוזמן נרשם כנכשל. עד כאן כשל בשליפה החזיר רשימה ריקה, וגיבוי בלי אף קובץ הועלה ל-Drive כהצלחה.
        """
        meta_list: List[Dict[str, Any]] = []
        projection = {
            "_id": 0,
            "file_name": 1,
            "code": 1,
            "programming_language": 1,
            "description": 1,
            "tags": 1,
            "is_favorite": 1,
            "is_pinned": 1,
            "pin_order": 1,
            "version": 1,
            "created_at": 1,
            "updated_at": 1,
        }
        for file_doc in self.db.iter_latest_active_snippets(int(user_id), projection=projection):
            file_name = file_doc["file_name"]
            zf.writestr(_safe_zip_path(f"files/{file_name}"), _text_field(file_doc, "code", file_name))
            meta_list.append({
                "file_name": file_name,
                "programming_language": file_doc.get("programming_language", ""),
                "description": file_doc.get("description", ""),
                "tags": list(file_doc.get("tags") or []),
                "is_favorite": bool(file_doc.get("is_favorite", False)),
                "is_pinned": bool(file_doc.get("is_pinned", False)),
                "pin_order": file_doc.get("pin_order", 0),
                "version": file_doc.get("version", 1),
                "created_at": _dt_to_str(file_doc.get("created_at")),
                "updated_at": _dt_to_str(file_doc.get("updated_at")),
            })

        # המסד אינו ממיין (מיון של המסמכים המלאים חוסם בזיכרון); את המטא-דאטה, בלי התוכן, ממיינים כאן.
        meta_list.sort(key=lambda meta: meta["file_name"])
        return meta_list

    def _export_large_files(self, zf: zipfile.ZipFile, user_id: int) -> List[Dict]:
        """מייצא את כל הקבצים הגדולים — תוכן + מטאדאטה, באותה זרימה ובאותו ערוץ כשל כמו ``_export_regular_files``.

        עד כאן כל קובץ נשלף בשאילתה נפרדת (``get_large_file``), ושליפה שנכשלה החזירה ``None`` — והקובץ נכתב לגיבוי **בלי תוכן**, בגיבוי שדווח כהצלחה.
        """
        meta_list: List[Dict[str, Any]] = []
        projection = {
            "_id": 0,
            "file_name": 1,
            "content": 1,
            "programming_language": 1,
            "description": 1,
            "tags": 1,
            "file_size": 1,
            "lines_count": 1,
            "created_at": 1,
            "updated_at": 1,
        }
        for file_doc in self.db.iter_latest_active_large_files(int(user_id), projection=projection):
            file_name = file_doc["file_name"]
            zf.writestr(_safe_zip_path(f"large_files/{file_name}"), _text_field(file_doc, "content", file_name))
            meta_list.append({
                "file_name": file_name,
                "programming_language": file_doc.get("programming_language", ""),
                "description": file_doc.get("description", ""),
                "tags": list(file_doc.get("tags") or []),
                "file_size": file_doc.get("file_size", 0),
                "lines_count": file_doc.get("lines_count", 0),
                "created_at": _dt_to_str(file_doc.get("created_at")),
                "updated_at": _dt_to_str(file_doc.get("updated_at")),
            })

        meta_list.sort(key=lambda meta: meta["file_name"])
        return meta_list

    def _export_collections(self, user_id: int) -> Dict[str, Any]:
        """מייצא אוספים + הפריטים שלהם.

        ``CollectionsManager`` תופס את כשל המסד בעצמו ומחזיר ``ok: False``, ולכן הערך נבדק כאן והופך ל-``BackupReadFailed``. **אוסף שנמחק בין שתי הקריאות אינו כשל:** הוא מזוהה לפי ``COLLECTION_NOT_FOUND`` ולא לפי טקסט השגיאה, ויוצא גם מרשימת האוספים — אחרת השחזור היה יוצר אוסף ריק במקומו.
        """
        from database.collections_manager import COLLECTION_NOT_FOUND, CollectionsManager

        mgr = CollectionsManager(self._source_db())
        # כולל אוספים בארכיון — הגיבוי חייב לשמר גם אותם
        result = mgr.list_collections(user_id, limit=500, include_archived=True)
        if not result.get("ok"):
            raise BackupReadFailed("could not list the collections")

        collections: List[Dict[str, Any]] = []
        all_items: List[Dict[str, Any]] = []
        for coll in result.get("collections", []):
            cid = coll.get("id")
            if not cid:
                continue
            items_res = mgr.get_collection_items(user_id, cid, page=1, per_page=5000, fetch_all=True)
            if not items_res.get("ok"):
                if items_res.get("code") == COLLECTION_NOT_FOUND:
                    continue
                raise BackupReadFailed("could not read the items of a collection")
            collections.append(coll)
            for item in items_res.get("items", []):
                item["_collection_id"] = cid
                all_items.append(item)

        return {"collections": collections, "items": all_items}

    def _export_bookmarks(self, user_id: int) -> List[Dict]:
        """מייצא סימניות: רשימה שטוחה אחת, שקל לשחזר אותה.

        קודם מהמסמכים עצמם (``_read_bookmark_documents``), וכשהקריאה הזו נכשלת — מ-``BookmarksManager`` (``_read_grouped_bookmarks``), שלא מחזיר את פרטי העוגן. הנפילה למסלול השני נרשמת בלוג, וכשגם הוא נכשל הייצוא כולו נכשל.
        """
        raw_db = self._source_db()
        try:
            return self._read_bookmark_documents(raw_db, user_id)
        except Exception:
            logger.warning("personal backup: reading the bookmark documents failed; using the grouped read, without anchor details", exc_info=True)
        return self._read_grouped_bookmarks(raw_db, user_id)

    @staticmethod
    def _read_bookmark_documents(raw_db, user_id: int) -> List[Dict]:
        """הסימניות מהמסמכים שבמסד, עם פרטי העוגן (``anchor_id``, ``anchor_text``, ``anchor_type``)."""
        cur = raw_db.file_bookmarks.find(
            {"user_id": int(user_id), "valid": {"$ne": False}},
            {"_id": 0},
        )
        raw_docs = _read_sorted(cur, "created_at", -1, limit=BOOKMARKS_EXPORT_LIMIT)
        out: List[Dict[str, Any]] = []
        for d in raw_docs:
            if not isinstance(d, dict):
                continue
            file_name = str(d.get("file_name") or "")
            if not file_name:
                continue
            try:
                line_number = int(d.get("line_number") or 1)
            except Exception:
                line_number = 1
            anchor_id_val = d.get("anchor_id")
            anchor_id_str = (
                str(anchor_id_val).strip()
                if isinstance(anchor_id_val, str) and str(anchor_id_val).strip()
                else ""
            )
            out.append(
                {
                    "file_name": file_name,
                    "file_path": str(d.get("file_path") or file_name),
                    "line_number": line_number,
                    "line_text_preview": str(d.get("line_text_preview") or ""),
                    "note": str(d.get("note") or ""),
                    "color": str(d.get("color") or "yellow"),
                    "created_at": _dt_to_str(d.get("created_at")),
                    "updated_at": _dt_to_str(d.get("updated_at")),
                }
            )
            # הוסף שדות עוגן רק כאשר קיים anchor_id ממשי (לא ריק)
            if anchor_id_str:
                out[-1]["anchor_id"] = anchor_id_str
                if d.get("anchor_text"):
                    out[-1]["anchor_text"] = d.get("anchor_text")
                if d.get("anchor_type"):
                    out[-1]["anchor_type"] = d.get("anchor_type")
        return out

    @staticmethod
    def _read_grouped_bookmarks(raw_db, user_id: int) -> List[Dict]:
        """הסימניות דרך ``get_user_bookmarks``, שמחזיר אותן מקובצות לפי קובץ: ``{"files": [{"file_id", "file_name", "file_path", "bookmarks": [...]}]}``. כשל שם חוזר כ-``ok: False``, וכאן הוא הופך ל-``BackupReadFailed``."""
        from database.bookmarks_manager import BookmarksManager

        mgr = BookmarksManager(raw_db)
        result = mgr.get_user_bookmarks(user_id, limit=5000)
        if not result.get("ok"):
            raise BackupReadFailed("could not read the bookmarks")
        flat_bookmarks: List[Dict[str, Any]] = []
        for file_group in result.get("files", []):
            file_name = file_group.get("file_name", "")
            file_path = file_group.get("file_path", "")
            for bm in file_group.get("bookmarks", []):
                flat_bookmarks.append(
                    {
                        "file_name": file_name,
                        "file_path": file_path,
                        "line_number": bm.get("line_number", 1),
                        "line_text_preview": bm.get("line_text_preview", "") or "",
                        "note": bm.get("note", ""),
                        "color": bm.get("color", "yellow"),
                        "anchor_id": bm.get("anchor_id"),
                        "anchor_text": bm.get("anchor_text"),
                        "anchor_type": bm.get("anchor_type"),
                        "created_at": _dt_to_str(bm.get("created_at")),
                        "updated_at": _dt_to_str(bm.get("updated_at")),
                    }
                )
        return flat_bookmarks

    def _export_note_boards(self, user_id: int) -> List[Dict]:
        """מייצא את לוחות הפתקים עצמם.

        עד כה הייצוא קרא מ-``note_boards`` רק כדי להזליג ``board_name`` על
        כל פתק, ומסמכי הלוח לא נשמרו — כך שהלוחות נעלמו בשחזור לסביבה
        נקייה וכל הפתקים נחתו על לוח ברירת המחדל, בלי שגיאה אחת.

        ה-``_id`` אינו מיוצא: הוא חסר ערך בסביבה אחרת, בדיוק כמו
        ``file_id`` בפתקיות. השם הוא המפתח הקנוני לשיוך מחדש.

        כשל בקריאה עולה לקורא (``export_user_data``).
        """
        from note_boards import board_order

        cur = self._source_db().note_boards.find({"user_id": int(user_id)})
        raw = _read_sorted(cur, "order", 1, limit=BOARDS_EXPORT_LIMIT)

        out: List[Dict[str, Any]] = []
        for doc in raw:
            if not isinstance(doc, dict):
                continue
            name = str(doc.get("name") or "")
            if not name:
                continue
            out.append({
                "name": name,
                "is_default": bool(doc.get("is_default", False)),
                # שדה דליל: נכתב רק ב-PATCH. בלעדיו המשתמש מאבד את
                # בורר הלוחות המהיר, שנשען עליו.
                "is_pinned": bool(doc.get("is_pinned", False)),
                "order": board_order(doc),
                "created_at": _dt_to_str(doc.get("created_at")),
                "updated_at": _dt_to_str(doc.get("updated_at")),
            })
        return out

    def _export_sticky_notes(self, user_id: int) -> List[Dict]:
        """מייצא פתקיות.

        חשוב: שומרים file_name ו-scope_id (לא רק file_id) כדי שנוכל
        לעשות resolve בשחזור — כי file_id (ObjectId) ישתנה.

        **פתק על קובץ גדול** נשמר במסד רק עם ``file_id`` — ``_resolve_scope`` בוובאפ מחפש את הקובץ רק
        ב-``code_snippets`` — ולכן השם שלו נמצא כאן (``_resolve_note_files``) ונכתב לרשומה יחד עם
        ``file_source: "large"``, שאומר לשחזור לחפש אותו ב-``large_files``. בלי זה הוא לא שרד שחזור.

        **שרשורי התגובות** של כל פתק נכנסים לרשומה שלו (``threads``), דרך ``note_threads.threads_for_backup``.
        ה-``_id`` של הפתק נקרא רק כדי למצוא אותם, ואינו נכתב לגיבוי: הוא חסר ערך בחשבון אחר.

        **כל כשל עולה לקורא** (``export_user_data``) — גם כשרק קריאת שמות הלוחות נכשלה: פתקים בלי ``board_name``
        היו נוחתים כולם על לוח ברירת המחדל בשחזור.
        """
        raw_db = self._source_db()
        cur = raw_db.sticky_notes.find({"user_id": int(user_id)})
        notes = _read_sorted(cur, "updated_at", -1, limit=STICKY_NOTES_EXPORT_LIMIT)
        # פתק לוח מיוצא עם **שם** הלוח ולא רק עם המזהה: ה-``_id`` לא
        # יהיה תקף אחרי שחזור לסביבה אחרת, והשם הוא מה שמאפשר לשייך
        # מחדש. בלי זה פתקי לוח היו נופלים בשחזור על ה-``continue``
        # שדורש ``file_name``.
        board_names = {}
        for board in raw_db.note_boards.find({"user_id": int(user_id)}, {"name": 1}):
            board_names[str(board.get("_id"))] = str(board.get("name") or "")
        for note in notes:
            bid = str(note.get("board_id") or "")
            if bid and bid in board_names:
                note["board_name"] = board_names[bid]
        # המרת datetime ל-string
        from sticky_notes_target import DECISION_STAMP_FIELDS, FILES_PAGE_PIN_FIELD

        for note in notes:
            # ``archived_at`` — הזמן שבו הפתק הועבר לארכיון, ושדה היעד שלו
            # (``sticky_notes_target``). ``_restore_archive_note`` קורא אותו בחזרה.
            # ``FILES_PAGE_PIN_FIELD`` — מתי פתק הלוח ננעץ לעמוד הקבצים;
            # ``_restore_files_page_pins`` קורא אותו בחזרה.
            # ``DECISION_STAMP_FIELDS`` — החותמת "הוחלט בלעדיך" ו"נראתה"; ``_restored_note_doc`` קורא אותם בחזרה.
            # האסימון של ההדלקה אינו תאריך ויוצא כמו שהוא; השחזור נותן אסימון חדש
            # (``decision_stamp_restored_fields``).
            for key in ("created_at", "updated_at", "remind_at", "archived_at", FILES_PAGE_PIN_FIELD,
                        *DECISION_STAMP_FIELDS):
                if key in note and isinstance(note[key], datetime):
                    note[key] = note[key].isoformat()

        self._attach_note_files(raw_db, int(user_id), notes)
        self._attach_note_threads(raw_db, int(user_id), notes)
        return notes

    @staticmethod
    def _attach_note_files(raw_db, user_id: int, notes: List[Dict[str, Any]]) -> None:
        """**שם הקובץ של פתקי קבצים שאין להם ``scope_id``** — פתק על קובץ גדול תמיד, ופתק ישן על קובץ רגיל.

        שאילתה אחת לכל אוסף (``_resolve_note_files``), ולא שאילתה לכל פתק. עד דצמבר 2026 החיפוש כאן היה
        פתק-פתק, רק ב-``code_snippets``, ועם ``file_id`` כמחרוזת מול ``_id`` שהוא ObjectId — כלומר לא מצא דבר
        אף פעם, ופתק על קובץ גדול יצא לגיבוי בלי שם ונעלם בשחזור. פתק שהקובץ שלו בקבצים הגדולים מקבל
        ``file_source: "large"``.
        """
        unresolved = [
            note for note in notes
            if _note_kind(note) == "file" and (not note.get("scope_id") or not note.get("file_name"))
        ]
        if not unresolved:
            return
        resolved = _resolve_note_files(raw_db, user_id, [str(note.get("file_id") or "") for note in unresolved])
        for note in unresolved:
            hit = resolved.get(str(note.get("file_id") or ""))
            if hit is None:
                continue
            file_name, source = hit
            if not note.get("file_name"):
                note["file_name"] = file_name
            if source == FILE_SOURCE_LARGE:
                note["file_source"] = FILE_SOURCE_LARGE

    @staticmethod
    def _attach_note_threads(raw_db, user_id: int, notes: List[Dict[str, Any]]) -> None:
        """שרשורי התגובות של כל פתק, לתוך הרשומה שלו (``threads``) — שאילתה אחת לכל הפתקים — וה-``_id`` של
        הפתק, לתוך ``backup_id``.

        **``backup_id`` הוא הזהות של הפתק, ולא יעד.** השחזור משייך פתק לפי היעד שלו (שם הקובץ, שם הלוח), ולפי
        הזהות הוא יודע אם הפתק כבר בחשבון: אותו פתק שעוד קיים (שחזור לאותו חשבון), או פתק שכבר שוחזר ממנו
        (``restored_from``). כך שני פתקים שונים עם אותו גוף על אותו יעד חוזרים שניהם, ושחזור חוזר אינו מכפיל.

        ``note_id`` של שרשור הוא תמיד ה-``_id`` הקנוני של הפתק (``note_threads.is_canonical_note_id``), ולכן
        פתק שה-``_id`` שלו בצורה אחרת לא יכול היה לקבל שרשור, ואינו נשאל.

        **כשל בקריאת השרשורים מכשיל את הגיבוי** (עולה לקורא, כמו ``_export_regular_files``): גיבוי בלי השרשורים
        שמדווח כהצלחה היה גיבוי חלקי, והגיבוי המתוזמן היה מנקה בגללו גיבויים ישנים ושלמים.
        """
        import note_threads as nt

        note_ids = [str(note.get("_id")) for note in notes if nt.is_canonical_note_id(str(note.get("_id")))]
        threads = nt.threads_for_backup(raw_db[nt.NOTE_THREADS_COLLECTION], user_id=user_id, note_ids=note_ids)
        for note in notes:
            note_id = note.pop("_id", None)
            if note_id is not None:
                note["backup_id"] = str(note_id)
            thread_records = threads.get(str(note_id))
            if thread_records:
                note["threads"] = thread_records

    def _export_preferences(self, user_id: int) -> Dict[str, Any]:
        """מייצא העדפות משתמש. משתמש בלי העדפות הוא מילון ריק; כשל בקריאה עולה לקורא."""
        doc = self._source_db().user_preferences.find_one({"user_id": user_id}, {"_id": 0})
        if not doc or not isinstance(doc, dict):
            return {}
        # המרת datetime
        for key, val in doc.items():
            if isinstance(val, datetime):
                doc[key] = val.isoformat()
        return doc

    def _export_drive_prefs(self, user_id: int) -> Dict[str, Any]:
        """מייצא העדפות Drive — של הוובאפ, השירות היחיד שמריץ את הגיבוי האישי (ראו drive_owner.py).

        ``read_drive_prefs`` ולא ``get_drive_prefs``: השנייה מחזירה ``None`` גם כשאין העדפות וגם כשהקריאה נכשלה.
        """
        return self.db.read_drive_prefs(user_id, owner=DRIVE_OWNER_WEBAPP)

    # ================================================================
    #  שחזור
    # ================================================================
    def restore_user_data(
        self,
        user_id: int,
        zip_bytes: bytes,
        *,
        overwrite: bool = False,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> Dict[str, Any]:
        """
        משחזר נתוני משתמש מקובץ ZIP.

        Args:
            user_id: מזהה המשתמש המשחזר
            zip_bytes: תוכן קובץ ה-ZIP
            overwrite: אם True, יוצר גרסה חדשה לקבצים קיימים (ההיסטוריה נשמרת)
            progress_cb: callback אופציונלי (percent: int, step: str) לדיווח התקדמות

        Returns:
            dict עם סיכום: {"ok": bool, "restored": {...}, "errors": [...]}

        **שחזור אחד לכל משתמש בו-זמנית — באחריות הקורא.** כל בדיקת "כבר קיים" כאן (זהות של פתק ושל שרשור, כפילות
        גוף, תקרות, שם תפוס) היא קריאה ואז כתיבה, ושני שחזורים מקבילים לאותו משתמש היו עוברים אותה שניהם וכותבים
        פעמיים. שני הקוראים — הראוטים ב-``webapp/backup_api.py`` — תובעים קודם את ``restore_jobs``, שהאינדקס
        הייחודי שלו מתיר שחזור רץ אחד למשתמש (``_claim_restore``). קורא חדש חייב לעבור באותה תביעה.
        """
        if len(zip_bytes) > MAX_RESTORE_ZIP_SIZE:
            return {
                "ok": False,
                "error": f"קובץ גדול מדי (מקסימום {MAX_RESTORE_ZIP_SIZE // (1024*1024)}MB)",
            }

        errors: List[str] = []
        restored = {
            "files": 0,
            "large_files": 0,
            "collections": 0,
            "collection_items": 0,
            "bookmarks": 0,
            "note_boards": 0,
            "sticky_notes": 0,
            "note_threads": 0,
            "preferences": False,
            "drive_prefs": False,
        }

        try:
            zf = zipfile.ZipFile(BytesIO(zip_bytes), "r")
        except zipfile.BadZipFile:
            return {"ok": False, "error": "קובץ ZIP לא תקין"}

        with zf:
            # הגנה מפני zip bomb — בדיקת גודל לא-דחוס מצטבר (best-effort לפי header)
            # בנוסף, כל קריאה בפועל מה-ZIP מוגבלת בגודל וב-budget מצטבר (ראה _ZipReadBudget).
            total_uncompressed = sum(info.file_size for info in zf.infolist())
            if total_uncompressed > MAX_UNCOMPRESSED_SIZE:
                return {
                    "ok": False,
                    "error": (
                        f"גודל לא-דחוס ({total_uncompressed // (1024*1024)}MB) "
                        f"חורג מהמקסימום ({MAX_UNCOMPRESSED_SIZE // (1024*1024)}MB)"
                    ),
                }

            # בדיקת קובץ בודד חריג (best-effort לפי header)
            for info in zf.infolist():
                if info.file_size > MAX_SINGLE_FILE_SIZE:
                    return {
                        "ok": False,
                        "error": (
                            f"הקובץ {info.filename} גדול מדי "
                            f"({info.file_size // (1024*1024)}MB, מקסימום {MAX_SINGLE_FILE_SIZE // (1024*1024)}MB)"
                        ),
                    }

            # Budget מצטבר לפי bytes לא-דחוסים שנקראים בפועל
            budget = _ZipReadBudget(MAX_UNCOMPRESSED_SIZE)

            # בדיקת גרסה
            try:
                info_raw = _read_zip_member_bytes_limited(
                    zf, "backup_info.json", max_bytes=MAX_SINGLE_FILE_SIZE, budget=budget
                )
                backup_info = json.loads(info_raw)
                version = backup_info.get("version", 0)
                if version > BACKUP_FORMAT_VERSION:
                    return {
                        "ok": False,
                        "error": f"גרסת גיבוי {version} לא נתמכת (נתמכת: {BACKUP_FORMAT_VERSION})",
                    }
            except KeyError:
                # אין backup_info — נמשיך בזהירות
                backup_info = {}
            except Exception as e:
                try:
                    logger.exception("שגיאה בקריאת backup_info", exc_info=True)
                except Exception:
                    pass
                errors.append("שגיאה בקריאת backup_info")
                backup_info = {}

            def _report(pct: int, step: str):
                if progress_cb:
                    try:
                        progress_cb(pct, step)
                    except Exception:
                        pass

            _report(5, "קורא מטאדאטה...")

            # 1) שחזור קבצים רגילים
            files_meta = self._read_json_from_zip(zf, "metadata/files.json", errors, budget=budget)
            regular_meta = (
                files_meta.get("regular_files", []) if isinstance(files_meta, dict) else []
            )
            _report(10, f"משחזר קבצים (0/{len(regular_meta)})...")
            restored["files"] = self._restore_regular_files(
                zf, user_id, regular_meta, overwrite, errors, budget=budget,
                progress_cb=lambda done, total: _report(
                    10 + int(40 * done / max(total, 1)),
                    f"משחזר קבצים ({done}/{total})...",
                ),
            )

            # 2) שחזור קבצים גדולים
            large_meta = (
                files_meta.get("large_files", []) if isinstance(files_meta, dict) else []
            )
            _report(50, f"משחזר קבצים גדולים (0/{len(large_meta)})...")
            restored["large_files"] = self._restore_large_files(
                zf, user_id, large_meta, overwrite, errors, budget=budget,
                progress_cb=lambda done, total: _report(
                    50 + int(15 * done / max(total, 1)),
                    f"משחזר קבצים גדולים ({done}/{total})...",
                ),
            )

            # 3) שחזור אוספים
            _report(65, "משחזר אוספים...")
            collections_data = self._read_json_from_zip(
                zf, "metadata/collections.json", errors, budget=budget
            )
            if isinstance(collections_data, dict):
                c, ci = self._restore_collections(user_id, collections_data, errors)
                restored["collections"] = c
                restored["collection_items"] = ci

            # 4) שחזור סימניות
            _report(75, "משחזר סימניות...")
            bookmarks_data = self._read_json_from_zip(zf, "metadata/bookmarks.json", errors, budget=budget)
            if isinstance(bookmarks_data, list):
                restored["bookmarks"] = self._restore_bookmarks(user_id, bookmarks_data, errors)

            # 4.5) שחזור לוחות — חייב לרוץ לפני הפתקיות, כי השיוך הוא לפי
            # שם הלוח. בסדר הפוך כל פתקי הלוח נוחתים על ברירת המחדל.
            _report(80, "משחזר לוחות...")
            boards_data = self._read_json_from_zip(
                zf, "metadata/note_boards.json", errors, budget=budget
            )
            if isinstance(boards_data, list):
                restored["note_boards"] = self._restore_note_boards(
                    user_id, boards_data, errors
                )

            # 5) שחזור פתקיות
            _report(85, "משחזר פתקיות...")
            notes_data = self._read_json_from_zip(
                zf, "metadata/sticky_notes.json", errors, budget=budget
            )
            if isinstance(notes_data, list):
                note_stats: Dict[str, int] = {}
                restored["sticky_notes"] = self._restore_sticky_notes(
                    user_id, notes_data, errors, stats=note_stats
                )
                restored["note_threads"] = int(note_stats.get("note_threads", 0))

            # 6) שחזור העדפות
            _report(92, "משחזר העדפות...")
            prefs_data = self._read_json_from_zip(
                zf, "metadata/preferences.json", errors, budget=budget
            )
            if isinstance(prefs_data, dict) and prefs_data:
                restored["preferences"] = self._restore_preferences(user_id, prefs_data, errors)

            # 7) שחזור העדפות Drive
            _report(96, "משחזר העדפות Drive...")
            drive_data = self._read_json_from_zip(zf, "metadata/drive_prefs.json", errors, budget=budget)
            if isinstance(drive_data, dict) and drive_data:
                restored["drive_prefs"] = self._restore_drive_prefs(user_id, drive_data, errors)

            _report(100, "השחזור הושלם")

        emit_event(
            "personal_backup_restore",
            user_id=user_id,
            restored_files=restored["files"],
            restored_large=restored["large_files"],
            errors_count=len(errors),
        )

        return {"ok": True, "restored": restored, "errors": errors}

    def _restore_regular_files(
        self,
        zf: zipfile.ZipFile,
        user_id: int,
        meta_list: List[Dict],
        overwrite: bool,
        errors: List[str],
        *,
        budget: "_ZipReadBudget",
        progress_cb: Optional[Callable[[int, int], None]] = None,
        batch_size: int = 20,
    ) -> int:
        """משחזר קבצי קוד רגילים.

        הערה חשובה לגבי overwrite:
        save_code_snippet תמיד עושה insert_one (גרסה חדשה) — זו מערכת versioning.
        - overwrite=False: מדלג על קבצים שכבר קיימים.
        - overwrite=True: יוצר גרסה חדשה (version N+1) של הקובץ הקיים,
          כך שהתוכן מהגיבוי הופך לגרסה האחרונה, אבל ההיסטוריה נשמרת.
        """
        from database.models import CodeSnippet

        count = 0
        total = len(meta_list)
        for idx, meta in enumerate(meta_list):
            # דיווח התקדמות + הפוגה בין מנות לתת ל-DB לנשום
            if progress_cb and idx % batch_size == 0:
                try:
                    progress_cb(idx, total)
                except Exception:
                    pass
            if idx > 0 and idx % batch_size == 0:
                time.sleep(0.05)
            file_name = meta.get("file_name", "")
            if not file_name:
                continue

            # בדיקת קיום
            existing = self.db.get_file(user_id, file_name)
            if existing and not overwrite:
                continue

            desired_is_favorite = bool(meta.get("is_favorite", False))
            desired_is_pinned = bool(meta.get("is_pinned", False))
            try:
                desired_pin_order = int(meta.get("pin_order", 0) or 0)
            except Exception:
                desired_pin_order = 0

            # קריאת תוכן מה-ZIP *לפני* פעולות כתיבה, כדי למנוע partial-update אם הקריאה נכשלת
            zip_path = _safe_zip_path(f"files/{file_name}")
            try:
                code_bytes = _read_zip_member_bytes_limited(
                    zf, zip_path, max_bytes=MAX_SINGLE_FILE_SIZE, budget=budget
                )
                code = code_bytes.decode("utf-8", errors="replace")
            except KeyError:
                errors.append(f"קובץ חסר ב-ZIP: {zip_path}")
                continue
            except Exception as e:
                try:
                    logger.exception("שגיאה בקריאת קובץ מהגיבוי: %s", zip_path, exc_info=True)
                except Exception:
                    pass
                errors.append(f"שגיאה בקריאת קובץ מהגיבוי: {zip_path}")
                continue

            # חשוב: כש-overwrite=True, ניישר מועדפים/נעיצה רק אחרי שהצלחנו לקרוא מה-ZIP
            # כדי למנוע שינוי מצב קיים כאשר שחזור התוכן נכשל.
            if existing and overwrite:
                # Favorites: set desired state using toggle (updates all versions)
                try:
                    current_fav = bool(self.db.is_favorite(user_id, file_name))
                    if current_fav != desired_is_favorite:
                        new_state = self.db.toggle_favorite(user_id, file_name)
                        if new_state is None:
                            errors.append(f"לא ניתן לעדכן מצב מועדפים עבור {file_name}")
                except Exception:
                    try:
                        logger.exception(
                            "שגיאה בעדכון מצב מועדפים בשחזור: %s", file_name, exc_info=True
                        )
                    except Exception:
                        pass
                    errors.append(f"שגיאה בעדכון מצב מועדפים עבור {file_name}")

                # Pinned: set desired state using toggle (updates all versions)
                try:
                    current_pinned = bool(self.db.is_pinned(user_id, file_name))
                    if current_pinned != desired_is_pinned:
                        out = self.db.toggle_pin(user_id, file_name)
                        if not isinstance(out, dict) or not bool(out.get("success", False)):
                            errors.append(f"לא ניתן לעדכן מצב נעיצה עבור {file_name}")
                except Exception:
                    try:
                        logger.exception("שגיאה בעדכון מצב נעיצה בשחזור: %s", file_name, exc_info=True)
                    except Exception:
                        pass
                    errors.append(f"שגיאה בעדכון מצב נעיצה עבור {file_name}")

                # Enforce pin order when pinned (even if content is identical and we skip saving)
                if desired_is_pinned:
                    try:
                        ok = self.db.reorder_pinned(user_id, file_name, desired_pin_order)
                        if ok is False:
                            errors.append(f"לא ניתן לעדכן סדר נעיצה עבור {file_name}")
                    except Exception:
                        try:
                            logger.exception("שגיאה בעדכון סדר נעיצה בשחזור: %s", file_name, exc_info=True)
                        except Exception:
                            pass
                        errors.append(f"שגיאה בעדכון סדר נעיצה עבור {file_name}")

            # דלג אם התוכן זהה לגרסה הקיימת (מונע גרסאות כפולות מיותרות)
            if existing and overwrite:
                existing_code = existing.get("code", "")
                if existing_code == code:
                    # אם התוכן זהה אבל מטאדאטה שונה (שפה/תיאור/תגיות) —
                    # עדיין ניצור גרסה חדשה כדי לעדכן את המטאדאטה לפי הגיבוי.
                    if _metadata_equivalent(existing, meta, default_lang="text"):
                        continue

            # שמירה — save_code_snippet ימצא גרסה קיימת ויעלה version אוטומטית
            try:
                snippet = CodeSnippet(
                    user_id=user_id,
                    file_name=file_name,
                    code=code,
                    programming_language=_restore_programming_language(meta, default_lang="text"),
                    description=str(meta.get("description", "") or ""),
                    tags=list(meta.get("tags") or []),
                    is_favorite=desired_is_favorite,
                    is_pinned=desired_is_pinned,
                    pin_order=desired_pin_order,
                    # התאריכים מהגיבוי. None שקול להתנהגות הקודמת, ולכן
                    # גיבוי ישן בלי השדות מתנהג כמו קודם.
                    created_at=_str_to_dt(meta.get("created_at")),
                    updated_at=_str_to_dt(meta.get("updated_at")),
                )
                # ``save_code_snippet`` מחזיר ``False`` בכשל ולא זורק (K11). עד דצמבר 2026 הערך לא נבדק,
                # וקובץ שלא נשמר נספר כמשוחזר בלי שורה בסיכום.
                if not self.db.save_code_snippet(snippet):
                    errors.append(f"שמירת הקובץ {file_name} נכשלה")
                    continue
                count += 1
            except Exception as e:
                try:
                    logger.exception("שגיאה בשמירת קובץ משוחזר: %s", file_name, exc_info=True)
                except Exception:
                    pass
                errors.append(f"שגיאה בשמירת {file_name}")

        return count

    def _restore_large_files(
        self,
        zf: zipfile.ZipFile,
        user_id: int,
        meta_list: List[Dict],
        overwrite: bool,
        errors: List[str],
        *,
        budget: "_ZipReadBudget",
        progress_cb: Optional[Callable[[int, int], None]] = None,
        batch_size: int = 20,
    ) -> int:
        """משחזר קבצים גדולים.

        הערה: save_large_file עושה delete + insert (upsert אמיתי),
        כך שב-overwrite=True הקובץ הקיים יוחלף בתוכן מהגיבוי.
        כדי להימנע מהחלפה מיותרת, בודקים אם התוכן זהה.
        """
        from database.models import LargeFile

        count = 0
        total = len(meta_list)
        for idx, meta in enumerate(meta_list):
            if progress_cb and idx % batch_size == 0:
                try:
                    progress_cb(idx, total)
                except Exception:
                    pass
            if idx > 0 and idx % batch_size == 0:
                time.sleep(0.05)
            file_name = meta.get("file_name", "")
            if not file_name:
                continue

            existing = self.db.get_large_file(user_id, file_name)
            if existing and not overwrite:
                continue

            zip_path = _safe_zip_path(f"large_files/{file_name}")
            try:
                content_bytes = _read_zip_member_bytes_limited(
                    zf, zip_path, max_bytes=MAX_SINGLE_FILE_SIZE, budget=budget
                )
                content = content_bytes.decode("utf-8", errors="replace")
            except KeyError:
                errors.append(f"קובץ גדול חסר ב-ZIP: {zip_path}")
                continue
            except Exception as e:
                try:
                    logger.exception("שגיאה בקריאת קובץ גדול מהגיבוי: %s", zip_path, exc_info=True)
                except Exception:
                    pass
                errors.append(f"שגיאה בקריאת קובץ גדול מהגיבוי: {zip_path}")
                continue

            # דלג אם התוכן זהה (מונע delete + insert מיותרים)
            if existing and overwrite:
                existing_content = existing.get("content", "")
                if existing_content == content:
                    if _metadata_equivalent(existing, meta, default_lang="text"):
                        continue

            try:
                large_file = LargeFile(
                    user_id=user_id,
                    file_name=file_name,
                    content=content,
                    programming_language=_restore_programming_language(meta, default_lang="text"),
                    file_size=len(content.encode("utf-8")),
                    lines_count=len(content.split("\n")),
                    description=meta.get("description", ""),
                    tags=list(meta.get("tags") or []),
                    created_at=_str_to_dt(meta.get("created_at")),
                    updated_at=_str_to_dt(meta.get("updated_at")),
                )
                # ``save_large_file`` מחזיר ``False`` בכשל ולא זורק — אותו K11 של ``save_code_snippet``.
                if not self.db.save_large_file(large_file):
                    errors.append(f"שמירת הקובץ הגדול {file_name} נכשלה")
                    continue
                count += 1
            except Exception as e:
                try:
                    logger.exception("שגיאה בשמירת קובץ גדול משוחזר: %s", file_name, exc_info=True)
                except Exception:
                    pass
                errors.append(f"שגיאה בשמירת קובץ גדול {file_name}")

        return count

    def _restore_collections(
        self,
        user_id: int,
        data: Dict[str, Any],
        errors: List[str],
    ) -> tuple:
        """משחזר אוספים ופריטים.

        **אוסף שכבר בחשבון** — לפי המזהה שלו (שחזור לאותו חשבון, גם אחרי שינוי שם), ואחרת לפי השם, רק כשיש בחשבון
        אוסף **אחד** בשם הזה ואוסף אחר מהגיבוי עוד לא מופה אליו — אינו נוצר שוב, והפריטים מהגיבוי נוספים אליו. כך שחזור
        חוזר לא יוצר כפילויות. האוסף הקיים **אינו משתנה**: לא הסדר, לא הארכיון ולא התיקיות שלו. שם אינו ייחודי, ולכן
        כשיש כמה אוספים בשם הזה, או שאוסף אחר מהגיבוי כבר מופה לאוסף בשם הזה, האוסף נוצר כאוסף נפרד ונכנס לסיכום
        (הכרעת המשתמש, דצמבר 2026). עד דצמבר 2026 ההתאמה הייתה לפי שם בלבד, ואוספים שונים באותו שם התמזגו לאחד.

        אוסף שנוצר מקבל את מה שהגיבוי שמר עליו: הסדר, הארכיון והתיקיות (לפי הסדר שבגיבוי). פריט מקבל את
        התיקייה, התגיות, הנעיצה והסדר שלו — ואת מצב העבודה רק בשולחן העבודה (``WORKSPACE_COLLECTION_NAME``):
        שם בלבד הוא נקבע ומוצג (``update_workspace_item_state``). עד דצמבר 2026 כל אלה הלכו לאיבוד, ואוסף
        מאורכב חזר כאוסף רגיל. ``rules`` אינו משוחזר: אין היום אוסף חכם במוצר.

        **שום דבר לא נדחה בשקט:** אוסף שהיצירה שלו נדחתה (למשל בתקרת 100 האוספים), פריטים שההוספה שלהם
        נדחתה, תיקייה שלא נוצרה, פריט שחזר לשורש כי התיקייה שלו לא קיימת, ופריטים שהתגיות שלהם מהגיבוי
        פסולות ולא שוחזרו — כל אחד מהם נכנס ל-``errors``.

        **המזהים שבגיבוי הם קלט חיצוני** (``_backup_ref``): מזהה אוסף שאינו מחרוזת אינו ממופה, ופריט שההפניה
        שלו לאוסף אינה מחרוזת נספר כרשומה פגומה. עד דצמבר 2026 מזהה כזה, למשל רשימה, זרק ``TypeError`` מחוץ
        ל-``try`` — והשחזור כולו נעצר לפני הסימניות, הלוחות והפתקים.
        """
        collections_count = 0
        items_count = 0

        try:
            from database.collections_manager import WORKSPACE_COLLECTION_NAME, CollectionsManager

            raw_db = getattr(self.db, "db", None)
            if raw_db is None:
                return 0, 0
            mgr = CollectionsManager(raw_db)
        except Exception as e:
            try:
                logger.exception("שגיאה באתחול CollectionsManager", exc_info=True)
            except Exception:
                pass
            errors.append("שגיאה באתחול CollectionsManager")
            return 0, 0

        # האוספים שכבר בחשבון — לפי מזהה ולפי שם, עם התיקיות שלהם, כי פריט מהגיבוי נכנס לאוסף קיים רק לתיקייה
        # שכבר יש בו. שם אינו ייחודי (``create_collection`` רק מוסיף סיומת ל-slug), ולכן לכל שם רשימה.
        existing_names: Dict[str, str] = {}
        existing_by_name: Dict[str, List[str]] = {}
        existing_folders: Dict[str, Set[str]] = {}
        # הרשימה לא נקראה — ``list_collections`` תופס בעצמו ומחזיר ``ok: False``, או שהקריאה זרקה. אז כל אוסף מהגיבוי
        # נוצר מחדש, ואוסף שכבר קיים יוכפל — עדיף כפילות מאוספים שלא שוחזרו, אבל **לא בשקט**: שורה בסיכום, אחרי הלולאה.
        listing_failed = True
        try:
            # כולל אוספים בארכיון — למניעת כפילות שם גם מול אוסף מאורכב קיים
            existing_result = mgr.list_collections(user_id, limit=500, include_archived=True)
            if existing_result.get("ok"):
                listing_failed = False
                for ec in existing_result.get("collections", []):
                    ec_id = ec.get("id")
                    if not isinstance(ec_id, str) or not ec_id:
                        continue
                    name = (ec.get("name") or "").strip()
                    existing_names[ec_id] = name
                    existing_folders[ec_id] = _folder_names(ec.get("folders"))
                    if name:
                        existing_by_name.setdefault(name, []).append(ec_id)
        except Exception:
            # ראו ``listing_failed``. הכשל בלוג, וההשלכה שלו בסיכום.
            logger.warning("restore: listing the existing collections failed", exc_info=True)

        old_to_new_id: Dict[str, str] = {}  # מיפוי ID ישן ← חדש
        names_by_id: Dict[str, str] = {}
        folders_by_id: Dict[str, Set[str]] = {}
        workspace_ids: Set[str] = set()

        collections = _backup_list(data, "collections", errors, "רשימת האוספים בגיבוי פגומה, והאוספים לא שוחזרו")
        # **התאמה לפי מזהה קודמת לשם.** אוסף מהגיבוי שהמזהה שלו כבר בחשבון (שחזור לאותו חשבון — גם אחרי שינוי שם) הוא
        # אותו אוסף. האוספים האלה נתפסים מראש, לפני הלולאה: אחרת אוסף אחר מהגיבוי באותו שם, שבא לפניו בסדר, היה נתפס
        # לפי השם לאוסף הזה — והפריטים של שני אוספים שונים היו נכתבים לאחד.
        claimed: Set[str] = {
            _backup_ref(coll.get("id")) for coll in collections
            if isinstance(coll, dict) and _backup_ref(coll.get("id")) in existing_names
        }
        for coll in collections:
            try:
                if not isinstance(coll, dict):
                    errors.append("דילגתי על רשומת אוסף פגומה בגיבוי")
                    continue
                old_id = _backup_ref(coll.get("id"))
                coll_name = (coll.get("name") or "אוסף משוחזר").strip()
                if old_id and old_id in old_to_new_id:
                    # הייצוא כותב כל אוסף פעם אחת. אוסף שני עם אותו מזהה הוא רשומה פגומה, והפריטים שמפנים למזהה
                    # הזה כבר ממופים לראשון.
                    errors.append(f"דילגתי על האוסף '{coll_name}': המזהה שלו מופיע בגיבוי יותר מפעם אחת")
                    continue

                # ההתאמה לאוסף קיים: לפי המזהה, ואחרת לפי השם — רק כשיש בחשבון אוסף **אחד** בשם הזה, ואוסף אחר מהגיבוי
                # עוד לא מופה אליו. אוסף קיים אינו משתנה; הפריטים נוספים אליו.
                existing_id = old_id if old_id in existing_names else None
                same_name = existing_by_name.get(coll_name, [])
                if existing_id is None and len(same_name) == 1 and same_name[0] not in claimed:
                    existing_id = same_name[0]
                ambiguous = existing_id is None and bool(same_name)
                if existing_id is not None:
                    claimed.add(existing_id)
                    if old_id:
                        old_to_new_id[old_id] = existing_id
                    names_by_id[existing_id] = existing_names.get(existing_id) or coll_name
                    folders_by_id[existing_id] = existing_folders.get(existing_id, set())
                    if existing_names.get(existing_id) == WORKSPACE_COLLECTION_NAME:
                        workspace_ids.add(existing_id)
                    continue

                sort_order = coll.get("sort_order")
                result = mgr.create_collection(
                    user_id=user_id,
                    name=coll_name,
                    description=coll.get("description", ""),
                    mode=coll.get("mode", "manual"),
                    icon=coll.get("icon"),
                    color=coll.get("color"),
                    is_favorite=coll.get("is_favorite", False),
                    sort_order=sort_order if isinstance(sort_order, int) and not isinstance(sort_order, bool) else None,
                )
                new_id = (result.get("collection") or {}).get("id") if result.get("ok") else None
                if not new_id:
                    errors.append(f"האוסף '{coll_name}' לא שוחזר: {result.get('error') or 'היצירה נכשלה'}")
                    continue
                if old_id:
                    old_to_new_id[old_id] = new_id
                names_by_id[new_id] = coll_name
                if coll_name == WORKSPACE_COLLECTION_NAME:
                    workspace_ids.add(new_id)
                collections_count += 1
                if ambiguous:
                    # הכרעת המשתמש (דצמבר 2026): אוסף נפרד ושורה בסיכום — לא ניחוש של אוסף קיים, ולא דילוג.
                    errors.append(
                        f"האוסף '{coll_name}' שוחזר כאוסף נפרד: לא ברור לאיזה מהאוספים בשם הזה בחשבון הוא שייך"
                    )

                if coll.get("is_archived") is True:
                    archived = mgr.update_collection(user_id, new_id, is_archived=True)
                    if not archived.get("ok"):
                        errors.append(f"האוסף '{coll_name}' שוחזר, אבל לא לארכיון")
                folders_by_id[new_id] = self._restore_collection_folders(mgr, user_id, new_id, coll_name, coll, errors)
            except Exception as e:
                try:
                    logger.exception("שגיאה ביצירת אוסף בשחזור", exc_info=True)
                except Exception:
                    pass
                errors.append(f"שגיאה ביצירת אוסף '{(coll or {}).get('name', '') if isinstance(coll, dict) else ''}'")

        if listing_failed and collections_count:
            errors.append(
                f"לא הצלחתי לקרוא את האוספים שכבר בחשבון, ולכן {collections_count} אוספים מהגיבוי שוחזרו כאוספים חדשים "
                "— ייתכן שחלקם כפולים לאוספים שכבר היו"
            )

        # שחזור פריטים
        items_by_collection: Dict[str, List[Dict]] = {}
        malformed_items = 0
        orphan_items = 0
        backup_cids = {_backup_ref(coll.get("id")) for coll in collections if isinstance(coll, dict)} - {""}
        for item in _backup_list(data, "items", errors, "רשימת הפריטים של האוספים בגיבוי פגומה, והפריטים לא שוחזרו"):
            if not isinstance(item, dict):
                malformed_items += 1
                continue
            # הייצוא כותב ``_collection_id`` לכל פריט. כשהמפתח קיים — רק הוא קובע: ערך פגום בו הוא רשומה פגומה, ולא סיבה
            # ליפול ל-``collection_id`` ולשחזר את הפריט לאוסף אחר בשקט. ``collection_id`` לבדו — גיבוי בלי המפתח.
            ref_key = "_collection_id" if "_collection_id" in item else "collection_id"
            old_cid = _backup_ref(item.get(ref_key))
            if not old_cid:
                # פריט בלי הפניה לאוסף, או עם הפניה שאינה מחרוזת או ריקה, הוא רשומה פגומה.
                malformed_items += 1
                continue
            new_cid = old_to_new_id.get(old_cid)
            if not new_cid:
                # פריט של אוסף שהיצירה שלו נכשלה כבר מכוסה בשורה של האוסף; פריט שהאוסף שלו בכלל לא בגיבוי — לא.
                if old_cid not in backup_cids:
                    orphan_items += 1
                continue
            items_by_collection.setdefault(new_cid, []).append(item)
        if malformed_items:
            errors.append(f"דילגתי על {malformed_items} רשומות פריט פגומות באוספים")
        if orphan_items:
            errors.append(f"דילגתי על {orphan_items} פריטים שהאוסף שלהם אינו בגיבוי")

        for new_cid, items in items_by_collection.items():
            coll_name = names_by_id.get(new_cid, "")
            try:
                add_items, to_root, without_tags, malformed = _restored_collection_items(
                    mgr, items, folders=folders_by_id.get(new_cid, set()), is_workspace=new_cid in workspace_ids,
                )
                if malformed:
                    errors.append(f"דילגתי על {malformed} פריטים באוסף '{coll_name}': אין להם שם קובץ")
                if to_root:
                    errors.append(
                        f"{to_root} פריטים באוסף '{coll_name}' חזרו לשורש האוסף: התיקייה שלהם אינה קיימת בו"
                    )
                if without_tags:
                    # ``add_items`` אינו נוגע בתגיות כשהשדה חסר: פריט חדש נוסף בלי תגיות, ופריט שכבר היה באוסף שומר
                    # את שלו. השחזור אינו יודע מראש איזה מהם, ולכן השורה אומרת את שניהם.
                    errors.append(
                        f"התגיות מהגיבוי של {without_tags} פריטים באוסף '{coll_name}' פסולות, ולא שוחזרו: "
                        "פריט חדש נוסף בלי תגיות, ופריט שכבר היה באוסף שומר את התגיות שלו"
                    )
                if add_items:
                    result = mgr.add_items(user_id, new_cid, add_items)
                    if not result.get("ok"):
                        errors.append(
                            f"הפריטים של האוסף '{coll_name}' לא שוחזרו: {result.get('error') or 'ההוספה נכשלה'}"
                        )
                        continue
                    items_count += int(result.get("added", 0) or 0)
                    failed = int(result.get("failed", 0) or 0)
                    if failed:
                        errors.append(f"{failed} פריטים באוסף '{coll_name}' לא נכתבו")
            except Exception as e:
                try:
                    logger.exception("שגיאה בהוספת פריטים לאוסף בשחזור", exc_info=True)
                except Exception:
                    pass
                errors.append(f"שגיאה בהוספת פריטים לאוסף '{coll_name}'" if coll_name else "שגיאה בהוספת פריטים לאוסף")

        return collections_count, items_count

    @staticmethod
    def _restore_collection_folders(
        mgr: Any, user_id: int, collection_id: str, coll_name: str, coll: Dict[str, Any], errors: List[str]
    ) -> Set[str]:
        """יוצר באוסף שנוצר עכשיו את התיקיות שלו מהגיבוי, לפי הסדר שבו הן היו (``sort_order``). מחזיר את
        השמות שנוצרו — רק לתיקייה כזו פריט מהגיבוי נכנס (``_restored_collection_items``).

        דרך ``create_folder``, שבודק שם, אייקון ותקרת תיקיות — כלומר אותם כללים של יצירה מהממשק. תיקייה
        שנדחתה נכנסת לסיכום עם הסיבה.
        """
        raw_folders = coll.get("folders")
        if not isinstance(raw_folders, list):
            return set()

        def _order(folder: Dict[str, Any]) -> int:
            value = folder.get("sort_order")
            return value if isinstance(value, int) and not isinstance(value, bool) else 0

        created: Set[str] = set()
        for folder in sorted((f for f in raw_folders if isinstance(f, dict)), key=_order):
            name = folder.get("name")
            if not isinstance(name, str) or not name.strip():
                errors.append(f"דילגתי על תיקייה בלי שם באוסף '{coll_name}'")
                continue
            icon = folder.get("icon")
            result = mgr.create_folder(user_id, collection_id, name, icon if isinstance(icon, str) else None)
            if result.get("ok"):
                created.add(name.strip())
            else:
                errors.append(
                    f"התיקייה '{name.strip()}' באוסף '{coll_name}' לא שוחזרה: {result.get('error') or 'היצירה נכשלה'}"
                )
        return created

    def _restore_bookmarks(self, user_id: int, bookmarks: List[Dict], errors: List[str]) -> int:
        """משחזר סימניות (best-effort).

        חשוב:
        - לא משתמשים ב-toggle_bookmark כי הוא מוחק סימניה קיימת באותו מיקום.
        - במקום זה, עושים insert ישיר לקולקציה (אחרי בדיקת כפילות).
        - toggle_bookmark גם דורש file_name ו-file_path כפרמטרים חובה.
        """
        count = 0
        try:
            raw_db = getattr(self.db, "db", None)
            if raw_db is None:
                return 0

            for bm in bookmarks:
                try:
                    file_name = bm.get("file_name", "")
                    if not file_name:
                        continue
                    # מצא את הקובץ המשוחזר כדי לקבל file_id חדש
                    file_doc = self.db.get_file(user_id, file_name)
                    if not file_doc:
                        continue
                    file_id = str(file_doc.get("_id", ""))
                    if not file_id:
                        continue

                    line_number = bm.get("line_number", 1)
                    anchor_id = bm.get("anchor_id")
                    anchor_id_str = (
                        str(anchor_id).strip()
                        if isinstance(anchor_id, str) and str(anchor_id).strip()
                        else ""
                    )

                    # בדיקת כפילות — לפי anchor_id אם קיים, אחרת לפי line_number
                    if anchor_id_str:
                        existing = raw_db.file_bookmarks.find_one(
                            {"user_id": user_id, "file_id": file_id, "anchor_id": anchor_id_str}
                        )
                    else:
                        existing = raw_db.file_bookmarks.find_one(
                            {"user_id": user_id, "file_id": file_id, "line_number": line_number}
                        )
                    if existing:
                        continue

                    # שעון אחד לרשומה: שתי קריאות נפרדות ל-``now()`` היו
                    # מייצרות הפרש מיקרו-שניות בין היצירה לעדכון, ורשומה
                    # טרייה הייתה נראית "נערכה". אותו invariant שנקבע
                    # ב-``database/models.py``.
                    now = datetime.now(timezone.utc)
                    # insert ישיר (לא toggle!) כדי לא למחוק סימניות קיימות
                    doc = {
                        "user_id": user_id,
                        "file_id": file_id,
                        "file_name": file_name,
                        "file_path": bm.get("file_path", file_name),
                        "line_number": line_number,
                        "line_text_preview": (bm.get("line_text_preview") or bm.get("line_text", "") or "")[:100],
                        "note": bm.get("note", ""),
                        "color": bm.get("color", "yellow"),
                        "valid": True,
                        "sync_status": "synced",
                        "sync_confidence": 1.0,
                        "created_at": _str_to_dt(bm.get("created_at")) or now,
                        "updated_at": _str_to_dt(bm.get("updated_at")) or now,
                    }
                    # הוסף שדות עוגן רק כאשר קיים anchor_id ממשי (לא ריק)
                    if anchor_id_str:
                        doc["anchor_id"] = anchor_id_str
                        if bm.get("anchor_text"):
                            doc["anchor_text"] = bm.get("anchor_text")
                        if bm.get("anchor_type"):
                            doc["anchor_type"] = bm.get("anchor_type")
                    raw_db.file_bookmarks.insert_one(doc)
                    count += 1
                except Exception:
                    try:
                        # log full details server-side, keep user-facing error sanitized
                        logger.exception("שגיאה בשחזור סימנייה (פריט בודד)", exc_info=True)
                    except Exception:
                        pass
                    try:
                        ctx_file = str((bm or {}).get("file_name") or "")
                    except Exception:
                        ctx_file = ""
                    try:
                        ctx_ln = int((bm or {}).get("line_number") or 0)
                    except Exception:
                        ctx_ln = 0
                    try:
                        ctx_anchor = (bm or {}).get("anchor_id")
                        ctx_anchor = str(ctx_anchor).strip() if isinstance(ctx_anchor, str) else ""
                    except Exception:
                        ctx_anchor = ""
                    if ctx_anchor:
                        errors.append(f"שגיאה בשחזור סימנייה עבור {ctx_file} (anchor_id={ctx_anchor})")
                    elif ctx_file and ctx_ln:
                        errors.append(f"שגיאה בשחזור סימנייה עבור {ctx_file} (שורה {ctx_ln})")
                    elif ctx_file:
                        errors.append(f"שגיאה בשחזור סימנייה עבור {ctx_file}")
                    else:
                        errors.append("שגיאה בשחזור סימנייה")
                    continue
        except Exception as e:
            try:
                logger.exception("שגיאה בשחזור סימניות", exc_info=True)
            except Exception:
                pass
            errors.append("שגיאה בשחזור סימניות")

        return count

    # ``boards`` מגיע מ-``json.loads`` על ZIP שהמשתמש מעלה, ולכן איבר יכול
    # להיות כל דבר. ``List[Any]`` אומר את האמת ומשאיר את ה-isinstance משמעותי.
    def _restore_note_boards(self, user_id: int, boards: List[Any], errors: List[str]) -> int:
        """משחזר לוחות פתקים. חייב לרוץ **לפני** הפתקיות.

        ``_restore_board_note`` משייך פתק ללוח לפי שם; אם הלוחות עדיין לא
        קיימים הוא לא ימצא התאמה וכל הפתקים ינחתו על לוח ברירת המחדל —
        והשחזור "יצליח" בלי שגיאה אחת.

        לוח ``is_default`` מהגיבוי **מדולג במכוון**: ``one_default_per_user``
        הוא אינדקס ייחודי-חלקי, ולוח ברירת מחדל שני היה נדחה ב-E11000.
        הפתקים שהיו עליו מגיעים ללוח ברירת המחדל המקומי דרך הפולבק שכבר
        קיים, והשם שנקבע בחשבון היעד אינו נדרס — פעולה שאי אפשר לבטל.

        ``is_pinned`` שלו **כן** משוחזר על לוח ברירת המחדל המקומי: זו העדפת
        תצוגה שאינה דורשת לא את השם ולא את ה-``_id``, ובלעדיה מי שנעץ את לוח
        ברירת המחדל מאבד את ההעדפה בשחזור בעוד שמי שנעץ לוח רגיל מקבל אותה
        בחזרה. ערך ההחזרה של הפונקציה סופר לוחות שנוצרו, ולכן עדכון כזה אינו
        מגדיל אותו.
        """
        count = 0
        try:
            # הייבוא בתוך ה-try ולא לפניו: ``restore_user_data`` אינו עוטף
            # את הקריאה הזו, ולכן ``ImportError`` היה מפיל את כל השחזור
            # אחרי שקבצים, אוספים וסימניות כבר נכתבו — בעוד שכל שלב אחר
            # מתנוון ל-``errors`` וממשיך.
            from note_boards import board_order, ensure_default_board, normalize_board_name

            raw_db = getattr(self.db, "db", None)
            if raw_db is None:
                return 0

            # לוח ברירת המחדל המקומי חייב להתקיים לפני כל דה-דופליקציה.
            ensure_default_board(raw_db, int(user_id))

            # קבוצת שמות מנורמלים — אותה נורמליזציה שבה נכתבים השמות, כדי
            # ששאילתה לא תחפש בצורה אחת מה שנכתב בצורה אחרת. קבוצה ולא מפה,
            # כי כל מה שנדרש כאן הוא נוכחות וספירה; מפה שערכיה אינם נקראים
            # רק מזמינה הסתמכות עתידית על מזהה שאיש לא אימת.
            existing: Set[str] = set()
            top_order = 0
            try:
                for doc in raw_db.note_boards.find({"user_id": int(user_id)}):
                    if not isinstance(doc, dict):
                        continue
                    existing.add(normalize_board_name(doc.get("name")))
                    top_order = max(top_order, board_order(doc))
            except Exception:
                pass

            for board in boards:
                try:
                    if not isinstance(board, dict):
                        continue
                    # ברירת המחדל של סביבת היעד מנצחת — ראו הדוקסטרינג.
                    # השם, ה-``_id`` ו-``is_default`` אינם נגעים; ``is_pinned``
                    # כן משוחזר. המפתח הוא ``is_default`` ולא השם, כי
                    # ``one_default_per_user`` מבטיח שהוא יחיד, בעוד שהשם
                    # בחשבון היעד עשוי להיות אחר לגמרי.
                    if bool(board.get("is_default", False)):
                        raw_pinned = board.get("is_pinned", False)
                        if not isinstance(raw_pinned, bool):
                            errors.append("נעיצת לוח ברירת המחדל לא שוחזרה")
                            continue
                        want_pinned = raw_pinned
                        raw_db.note_boards.update_one(
                            {"user_id": int(user_id), "is_default": True},
                            {"$set": {"is_pinned": want_pinned, "updated_at": datetime.now(timezone.utc)}},
                        )
                        # ``modified_count`` הוא 0 גם כשהערך כבר היה נכון,
                        # ולכן אינו מבחין בין הצלחה לכישלון. האימות הוא
                        # קריאה חוזרת של המצב.
                        confirmed_default = raw_db.note_boards.find_one(
                            {"user_id": int(user_id), "is_default": True}
                        )
                        if not confirmed_default or bool(confirmed_default.get("is_pinned", False)) != want_pinned:
                            errors.append("נעיצת לוח ברירת המחדל לא שוחזרה")
                        continue
                    name = normalize_board_name(board.get("name"))
                    if name in existing:
                        continue

                    # התקרה נאכפת גם בשחזור, כמו מכסות הפתקים — אחרת זו
                    # אכיפה עם דלת אחורית.
                    if len(existing) >= int(MAX_BOARDS_PER_USER):
                        errors.append("דילגתי על לוחות: חריגה מתקרת הלוחות")
                        break

                    top_order += 1
                    now = datetime.now(timezone.utc)
                    doc = {
                        "user_id": int(user_id),
                        "name": name,
                        "is_default": False,
                        "is_pinned": bool(board.get("is_pinned", False)),
                        "order": top_order,
                        "created_at": _str_to_dt(board.get("created_at")) or now,
                        "updated_at": _str_to_dt(board.get("updated_at")) or now,
                    }
                    res = raw_db.note_boards.insert_one(doc)
                    new_id = getattr(res, "inserted_id", None)
                    # אימות בקריאה חוזרת — ``inserted_id`` אינו הוכחה שהמסמך
                    # קיים — ולפי המזהה שהוכנס, לא לפי השם: אין אינדקס ייחודי
                    # על השם, ולכן חיפוש לפי שם היה נענה גם על ידי לוח אחר
                    # שכבר קיים באותו שם ומאשר insert שנכשל. כלומר בדיקה
                    # שאינה מסוגלת להיכשל.
                    confirmed = raw_db.note_boards.find_one({"_id": new_id}) if new_id is not None else None
                    if not confirmed:
                        errors.append(f"הלוח '{name}' לא נכתב בפועל")
                        continue
                    existing.add(name)
                    count += 1
                except Exception:
                    try:
                        logger.exception("שגיאה בשחזור לוח (פריט בודד)", exc_info=True)
                    except Exception:
                        pass
                    errors.append(f"שגיאה בשחזור לוח '{str((board or {}).get('name') or '')}'")
                    continue
        except Exception:
            try:
                logger.exception("שגיאה בשחזור לוחות", exc_info=True)
            except Exception:
                pass
            errors.append("שגיאה בשחזור לוחות")

        return count

    # ------------------------------------------------------------------ פתקים
    @staticmethod
    def _note_label(note: Dict[str, Any]) -> str:
        """איך פתק נקרא בשורה של סיכום השחזור — ``note_label``: השם, או השורה הראשונה של התוכן."""
        from sticky_notes_target import note_label

        return note_label(note) or "בלי שם"

    @staticmethod
    def _count_notes(raw_db, query: Dict[str, Any]) -> Optional[int]:
        """כמה פתקים עונים ל-``query`` — או ``None`` כשהספירה נכשלה (``check_note_quota`` דוחה עליו)."""
        try:
            return int(raw_db.sticky_notes.count_documents(query))
        except PyMongoError:
            logger.warning("restore: counting sticky notes for a quota failed", exc_info=True)
            return None

    def _quota_check(self, count: Optional[int], cap: int, note: Dict[str, Any], where: str) -> None:
        """תקרת פתקים בשחזור — אותה ``check_note_quota`` של מסלולי היצירה. חריגה ← ``_NoteRestoreSkipped``.

        המכסות חלות גם על שחזור: בלי זה גיבוי גדול היה עוקף תקרה שנאכפת בכל מסלול אחר — "אכיפה" עם דלת
        אחורית. ספירה שנכשלה נסגרת, כמו בכל מסלול אחר, ולכן גם היא מדלגת על הפתק — עם סיבה משלה.
        """
        from sticky_notes_target import NoteQuotaExceeded, NoteQuotaUnknown, check_note_quota

        try:
            check_note_quota(count, cap)
        except NoteQuotaUnknown as exc:
            raise _NoteRestoreSkipped(
                f"דילגתי על הפתק '{self._note_label(note)}': לא הצלחתי לבדוק כמה פתקים כבר יש {where}"
            ) from exc
        except NoteQuotaExceeded as exc:
            raise _NoteRestoreSkipped(
                f"דילגתי על הפתק '{self._note_label(note)}': כבר יש {cap:,} פתקים {where}, וזו התקרה"
            ) from exc

    @staticmethod
    def _content_duplicate(raw_db, target_query: Dict[str, Any], doc: Dict[str, Any]) -> bool:
        """האם על אותו יעד כבר יש **אותו פתק** — לפי הגוף, כשאין זהות להשוות.

        - **פתק מגיבוי ישן (בלי זהות)** — אותו גוף על אותו יעד, מול כל הפתקים, כמו תמיד.
        - **פתק עם זהות** (``restored_from``, ``_backup_identity``) — הבדיקה שלו לפי הזהות כבר רצה בלולאה
          (``_restore_sticky_notes``). כאן נשאר רק פתק ששוחזר פעם **מגיבוי ישן** של אותו פתק, ואין לו זהות לזהות
          אותו בה. מה שכן נשמר עליו הוא זמן היצירה המקורי — גם השחזור שלפני הזהות העתיק אותו מהגיבוי — ולכן ההתאמה היא אותו
          גוף **ואותו** ``created_at``, מול פתקים בלי ``restored_from`` (שוויון ל-``None`` תופס גם שדה חסר). עד דצמבר
          2026 ההתאמה הייתה לפי הגוף בלבד, ופתק מקומי אחר עם אותו גוף — למשל פתק ריק על לוח ברירת המחדל — הספיק
          כדי שפתק מהגיבוי ידולג בשקט.
        """
        query = {**target_query, "content": doc["content"]}
        if doc.get("restored_from"):
            query["restored_from"] = None
            query["created_at"] = doc["created_at"]
        return raw_db.sticky_notes.find_one(query, {"_id": 1}) is not None

    def _insert_restored_note(
        self, raw_db, doc: Dict[str, Any], errors: List[str], *, title_taken: bool, where: str
    ) -> Any:
        """כותב פתק משוחזר ומחזיר את ה-``_id`` שנכתב.

        **שם שכבר תפוס ← הפתק חוזר בלי השם, ושורה בסיכום** (הכרעת המשתמש, דצמבר 2026): התוכן אינו הולך
        לאיבוד בגלל התנגשות של תווית. ``title_taken`` מגיע מ-``title_is_taken`` / ``repo_title_is_taken``,
        שנסגרות גם כשהבדיקה עצמה נכשלה. ואם המסד בכל זאת דוחה — השם נתפס בין הבדיקה לכתיבה — ``DuplicateKeyError``
        על פתק עם שם נכתב שוב פעם אחת, בלי השם. רק החריגה הזו נתפסת: כל כשל אחר עולה.

        ``inserted_id`` שחסר הוא כתיבה שאי אפשר לאשר, ולכן ``_NoteRestoreSkipped`` ולא ספירה (K11).
        """
        dropped_title = ""
        if doc.get("title") and title_taken:
            dropped_title = doc.pop("title")
        try:
            result = raw_db.sticky_notes.insert_one(doc)
        except DuplicateKeyError:
            if "title" not in doc:
                raise
            dropped_title = doc.pop("title")
            result = raw_db.sticky_notes.insert_one(doc)
        inserted_id = getattr(result, "inserted_id", None)
        if inserted_id is None:
            raise _NoteRestoreSkipped(f"הפתק '{self._note_label(doc)}' לא נכתב בפועל")
        # השורה נכתבת רק אחרי שהפתק נכתב: אחרת כשל בכתיבה היה משאיר בסיכום גם "שוחזר בלי השם" וגם "לא שוחזר".
        if dropped_title:
            errors.append(f"הפתק '{dropped_title}' שוחזר בלי השם: השם תפוס {where} (או שלא ניתן היה לבדוק)")
        return inserted_id

    def _restore_board_note(
        self, raw_db, user_id: int, note: Dict, errors: List[str], pins: Optional[List[Any]] = None
    ) -> Any:
        """משחזר פתק לוח. מחזיר את ה-``_id`` שנכתב, או ``None`` כשאותו פתק כבר נמצא על הלוח.

        השיוך הוא לפי **שם** הלוח ולא לפי מזהה, כי ה-``_id`` שבגיבוי לא
        יהיה תקף בסביבה אחרת. אין התאמה ⇒ לוח ברירת המחדל, שתמיד קיים —
        עדיף פתק שנחת במקום הלא-מדויק מאשר פתק שנעלם בשקט.

        **הנעיצה לעמוד הקבצים אינה נכתבת כאן.** פתק שהיה נעוץ נרשם ב-``pins`` —
        ``(המזהה החדש, זמן הנעיצה)`` — ו-``_restore_files_page_pins`` מחיל את הנעיצות
        אחרי שכל הפתקים שוחזרו, לפי סדר הנעיצה ולא לפי סדר הגיבוי, ובתקרה שלה.

        :raises _NoteRestoreSkipped: הפתק לא נכתב, והסיבה היא השורה לסיכום.
        """
        from note_boards import ensure_default_board, normalize_board_name
        from sticky_notes_target import (
            FILES_PAGE_PIN_FIELD,
            MAX_NOTES_PER_BOARD,
            MAX_NOTES_PER_USER,
            active_notes_filter,
            build_note_target,
            title_is_taken,
        )

        uid = int(user_id)
        # אותה נורמליזציה שבה נכתב השם. נורמליזציה בצד אחד בלבד היא הכשל
        # השקט: השאילתה רצה, מחזירה אפס, ולא זורקת.
        raw_board_name = note.get("board_name")
        board_name = normalize_board_name(raw_board_name) if isinstance(raw_board_name, str) and raw_board_name.strip() else ""
        target_board_id = None
        if board_name:
            try:
                match = raw_db.note_boards.find_one({"user_id": uid, "name": board_name}, {"_id": 1})
            except PyMongoError:
                # בלי הלוח שלו הפתק נוחת על לוח ברירת המחדל — עדיף מקום לא מדויק מפתק שנעלם — והכשל בלוג.
                logger.warning("restore: looking up a board by name failed; the note goes to the default board", exc_info=True)
                match = None
            if match:
                target_board_id = str(match.get("_id"))
        where = f"בלוח '{board_name}'" if target_board_id else "בלוח ברירת המחדל"
        if not target_board_id:
            target_board_id = ensure_default_board(raw_db, uid)
        if not target_board_id:
            raise _NoteRestoreSkipped(
                f"דילגתי על הפתק '{self._note_label(note)}': לא מצאתי את הלוח שלו, וגם לא את לוח ברירת המחדל"
            )

        # שעון אחד לרשומה — ראו ההערה ב-``_restore_bookmarks``.
        now = datetime.now(timezone.utc)
        doc = _restored_note_doc(
            note, kind="board", target=build_note_target(board_id=target_board_id), user_id=uid, now=now
        )
        if self._content_duplicate(raw_db, {"user_id": uid, "board_id": str(target_board_id)}, doc):
            return None

        self._quota_check(
            self._count_notes(raw_db, {"user_id": uid, "board_id": str(target_board_id)}),
            MAX_NOTES_PER_BOARD, note, where,
        )
        # פתקי הארכיון אינם נספרים בתקרת המשתמש — ההגדרה ב-``active_notes_filter``.
        self._quota_check(self._count_notes(raw_db, active_notes_filter(uid)), MAX_NOTES_PER_USER, note, "בחשבון")

        title = doc.get("title")
        taken = bool(title) and title_is_taken(
            raw_db.sticky_notes, user_id=uid, board_id=str(target_board_id), title=title
        )
        inserted_id = self._insert_restored_note(raw_db, doc, errors, title_taken=taken, where=where)
        if pins is not None:
            # קלט חיצוני (``_str_to_dt``): ערך שאינו זמן תקין פשוט אינו נעיצה.
            pinned_at = _str_to_dt(note.get(FILES_PAGE_PIN_FIELD))
            if pinned_at is not None:
                pins.append((inserted_id, pinned_at))
        return inserted_id

    def _restore_files_page_pins(self, raw_db, user_id: int, pins: List[Any], errors: List[str]) -> int:
        """מחיל את הנעיצות לעמוד הקבצים של פתקי לוח שזה עתה שוחזרו. מחזיר כמה ננעצו.

        **לפי סדר הנעיצה** — מהראשון שננעץ — כי כשאין מקום לכולם, הראשונים בתור הם שנשארים
        נעוצים, כמו בעמוד עצמו. **ובתקרה של** ``MAX_FILES_PAGE_PINNED_NOTES``, שנספרת לפני כל
        נעיצה כמו בראוט — שחזור אינו דלת אחורית לתקרה.

        **פתק שאין לו מקום חוזר בלי נעיצה**, ונשאר על הלוח שהשחזור הניח אותו עליו — הלוח שלו
        לפי שם, או לוח ברירת המחדל כשהלוח שלו אינו קיים. זה נכנס לסיכום השחזור (``errors``),
        כדי שלא ייעלם בשקט. **ספירה שנכשלה סוגרת**: הנעיצות שנותרו אינן נכתבות, הכשל נרשם
        בלוג ובסיכום, והפתקים עצמם כבר שוחזרו. רק ``PyMongoError`` נתפס — הסיכון שהמצב הזה
        הוצהר בשבילו (R10); חריגה אחרת היא באג, ועולה ל-``except`` של ``_restore_sticky_notes``.
        """
        from sticky_notes_target import (
            FILES_PAGE_PIN_FIELD,
            MAX_FILES_PAGE_PINNED_NOTES,
            active_notes_filter,
            any_board_note_filter,
            files_page_pinned_filter,
        )

        try:
            from pymongo.errors import PyMongoError
        except Exception:  # pragma: no cover - סביבת stub בלי pymongo
            class PyMongoError(Exception):  # type: ignore[no-redef]
                """אף פעם לא נזרקת — בלי pymongo אין כשל מסד לתפוס."""

        pinned = 0
        skipped = 0
        ordered = sorted(pins, key=lambda pin: pin[1])
        for index, (note_id, pinned_at) in enumerate(ordered):
            if note_id is None:
                # ``insert_one`` שלא החזיר מזהה — אין על מה לכתוב. אצל pymongo זה אינו קורה.
                logger.warning("restore: a restored board note has no inserted id, its files-page pin is dropped")
                skipped += 1
                continue
            try:
                count = int(raw_db.sticky_notes.count_documents(files_page_pinned_filter(int(user_id))))
            except PyMongoError:
                logger.warning("restore: counting the files-page pins failed; the remaining pins are dropped", exc_info=True)
                skipped += len(ordered) - index
                break
            if count >= MAX_FILES_PAGE_PINNED_NOTES:
                # **מלא — וגם השאר לא ייכנסו**: השחזור רק מוסיף נעיצות, ולכן אין טעם לספור שוב לכל
                # אחת. גיבוי של אלפי פתקי לוח היה שולח ספירה לכל נעיצה שנשארה אחרי שהתקרה התמלאה.
                skipped += len(ordered) - index
                break
            result = raw_db.sticky_notes.update_one(
                {
                    **any_board_note_filter(int(user_id)),
                    **active_notes_filter(int(user_id)),
                    "_id": note_id,
                    FILES_PAGE_PIN_FIELD: None,
                },
                {"$set": {FILES_PAGE_PIN_FIELD: pinned_at}},
            )
            if int(getattr(result, "modified_count", 0) or 0) == 1:
                pinned += 1
            else:
                # הפתק נכתב לפני רגע ואינו נעוץ, ולכן הפילטר היה אמור לתפוס. מודיעים — לא מניחים.
                logger.warning("restore: pinning restored note %s to the files page modified nothing", note_id)
                skipped += 1
        if skipped:
            errors.append(
                f"{skipped} פתקים שוחזרו בלי הנעיצה לעמוד הקבצים — "
                f"יש בו מקום ל-{MAX_FILES_PAGE_PINNED_NOTES} בלבד, או שלא הצלחתי לבדוק כמה כבר נעוצים."
            )
        return pinned

    def _restore_archive_note(self, raw_db, user_id: int, note: Dict, errors: List[str]) -> Any:
        """משחזר פתק ארכיון — **לארכיון**, עם השם שלו. מחזיר את ה-``_id`` שנכתב, או ``None`` כשכבר קיים.

        פתק ארכיון אינו נושא לוח או קובץ (ההעברה מחקה אותם), ולכן עד אוקטובר 2026 הוא נפל
        בשחזור על ה-``continue`` שדורש ``file_name`` — כלומר נעלם בלי סימן. השם עובר,
        כי הארכיון מנווט לפי שם.

        ``archived_at`` מהגיבוי הוא קלט חיצוני (``_str_to_dt``). ערך שאינו ניתן לפענוח
        אינו מפיל את הפתק: הוא היה בארכיון, וזה מה שנשמר — והזמן הוא זמן השחזור, שקובע
        רק את המקום שלו ברשימה. הכפילות נבדקת כמו בפתק לוח: אותו גוף בארכיון כבר קיים.

        :raises _NoteRestoreSkipped: הפתק לא נכתב, והסיבה היא השורה לסיכום.
        """
        from sticky_notes_target import MAX_ARCHIVED_NOTES_PER_USER, archived_notes_filter, build_note_target

        uid = int(user_id)
        # שעון אחד לרשומה — ראו ההערה ב-``_restore_bookmarks``.
        now = datetime.now(timezone.utc)
        target = build_note_target(archived_at=_str_to_dt(note.get("archived_at")) or now)
        doc = _restored_note_doc(note, kind="archive", target=target, user_id=uid, now=now)
        if self._content_duplicate(raw_db, archived_notes_filter(uid), doc):
            return None
        self._quota_check(
            self._count_notes(raw_db, archived_notes_filter(uid)), MAX_ARCHIVED_NOTES_PER_USER, note, "בארכיון"
        )
        # אין אינדקס שם ייחודי על הארכיון: הפילטר שלו דורש לוח או קובץ בריפו (``ONE_TITLE_PER_BOARD_INDEX``).
        return self._insert_restored_note(raw_db, doc, errors, title_taken=False, where="בארכיון")

    def _restore_repo_note(self, raw_db, user_id: int, note: Dict, errors: List[str], mirrored: Set[str]) -> Any:
        """משחזר פתק על קובץ בריפו ממורר. מחזיר את ה-``_id`` שנכתב, או ``None`` כשאותו פתק כבר נמצא שם.

        **רק כשהריפו ממורר כאן** (``mirrored``, הרשימה שהקורא קרא פעם אחת). ריפו שאינו ממורר ←
        ``_RepoNotMirrored``, והקורא מסכם את הדילוגים לפי ריפו. **הקובץ עצמו אינו נבדק בעץ:** פתק שהקובץ שלו כבר
        אינו בריפו הוא "יתום", ולזה יש ממשק (``list_repo_orphans``) — הוא חוזר, ומשם המשתמש מחליט. בזה השחזור
        שונה במכוון מ-``create_repo_note``, שלא יוצר פתק חדש על קובץ שאינו קיים (הכרעת המשתמש, דצמבר 2026).

        עד דצמבר 2026 פתק כזה נפל על ה-``continue`` שדורש ``file_name``, בלי שום שורה בסיכום.

        :raises _NoteRestoreSkipped: הפתק לא נכתב, והסיבה היא השורה לסיכום.
        """
        from sticky_notes_target import (
            MAX_NOTES_PER_REPO_FILE,
            MAX_NOTES_PER_USER,
            NoteTargetError,
            active_notes_filter,
            build_note_target,
            repo_notes_filter,
            repo_title_is_taken,
        )

        uid = int(user_id)
        raw_name, raw_path = note.get("repo_name"), note.get("repo_path")
        if not isinstance(raw_name, str) or not isinstance(raw_path, str):
            raise _NoteRestoreSkipped(f"דילגתי על הפתק '{self._note_label(note)}': הקובץ שלו בריפו פגום בגיבוי")
        try:
            target = build_note_target(repo_name=raw_name, repo_path=raw_path)
        except NoteTargetError as exc:
            raise _NoteRestoreSkipped(
                f"דילגתי על הפתק '{self._note_label(note)}': הקובץ שלו בריפו פגום בגיבוי"
            ) from exc
        repo_name, repo_path = target["repo_name"], target["repo_path"]
        if repo_name not in mirrored:
            raise _RepoNotMirrored(repo_name)
        where = f"על הקובץ {repo_path} בריפו {repo_name}"

        # שעון אחד לרשומה — ראו ההערה ב-``_restore_bookmarks``.
        now = datetime.now(timezone.utc)
        doc = _restored_note_doc(note, kind="repo", target=target, user_id=uid, now=now)
        scope = repo_notes_filter(uid, repo_name, repo_path)
        if self._content_duplicate(raw_db, scope, doc):
            return None
        # התקרה לקובץ נאכפת גם על אדמין (``MAX_NOTES_PER_REPO_FILE``), ו-``_quota_check`` ממילא אינו פוטר אף אחד.
        self._quota_check(self._count_notes(raw_db, scope), MAX_NOTES_PER_REPO_FILE, note, where)
        self._quota_check(self._count_notes(raw_db, active_notes_filter(uid)), MAX_NOTES_PER_USER, note, "בחשבון")

        title = doc.get("title")
        taken = bool(title) and repo_title_is_taken(
            raw_db.sticky_notes, user_id=uid, repo_name=repo_name, repo_path=repo_path, title=title
        )
        return self._insert_restored_note(raw_db, doc, errors, title_taken=taken, where=where)

    def _restore_file_note(
        self, raw_db, user_id: int, note: Dict, errors: List[str], legacy_files: Dict[str, tuple]
    ) -> Any:
        """משחזר פתק על קובץ. מחזיר את ה-``_id`` שנכתב, או ``None`` כשאותו פתק כבר נמצא על הקובץ.

        ה-``file_id`` מהגיבוי הוא ObjectId ישן שכבר לא תקף, ולכן הקובץ נמצא לפי **שם**:

        - **קובץ רגיל** — ``get_file``, ו-``scope_id`` חדש מ-``make_scope_id``, כמו ``_resolve_scope`` בוובאפ.
        - **קובץ גדול** (``file_source: "large"``, ראו ``_export_sticky_notes``) — ``get_large_file``. הפתק נכתב
          רק עם ``file_id``, בדיוק כמו שהוובאפ יוצר פתק על קובץ גדול: ``_resolve_scope`` אינו מכיר קבצים גדולים,
          ולכן אין לו ``scope_id`` ואין לו ``file_name``.

        **גיבוי שנוצר לפני שהייצוא שמר שם לפתקים בלי ``scope_id``**: ``legacy_files`` הוא מה ש-``_resolve_note_files``
        מצא בחשבון הזה לפי ה-``file_id`` הישן — שתקף רק כששחזור רץ באותה סביבה שבה נוצר הגיבוי. לא נמצא ←
        ``_NoteRestoreSkipped``, ולא דילוג שקט כמו עד דצמבר 2026.

        :raises _NoteRestoreSkipped: הפתק לא נכתב, והסיבה היא השורה לסיכום.
        """
        from sticky_notes_scope import make_scope_id
        from sticky_notes_target import MAX_NOTES_PER_USER, active_notes_filter, build_note_target

        uid = int(user_id)
        raw_name = note.get("file_name")
        file_name = raw_name if isinstance(raw_name, str) else ""
        source = note.get("file_source")
        if not file_name:
            hit = legacy_files.get(str(note.get("file_id") or ""))
            if hit:
                file_name, source = hit
        if not file_name:
            raise _NoteRestoreSkipped(
                f"דילגתי על הפתק '{self._note_label(note)}': בגיבוי אין את שם הקובץ שלו, ולא מצאתי את הקובץ לפי המזהה"
            )

        if source == FILE_SOURCE_LARGE:
            file_doc = self.db.get_large_file(uid, file_name)
            new_file_id = str(file_doc.get("_id") or "") if isinstance(file_doc, dict) else ""
            if not new_file_id:
                raise _NoteRestoreSkipped(f"דילגתי על פתקית: הקובץ הגדול לא נמצא ({file_name})")
            target = build_note_target(file_id=new_file_id)
            dup_query: Dict[str, Any] = {"user_id": uid, "file_id": new_file_id}
        else:
            file_doc = self.db.get_file(uid, file_name)
            new_file_id = str(file_doc.get("_id") or "") if isinstance(file_doc, dict) else ""
            # אם לא הצלחנו resolve לקובץ קיים — דלג כדי לא ליצור פתקיות יתומות
            if not new_file_id:
                raise _NoteRestoreSkipped(f"דילגתי על פתקית: הקובץ לא נמצא ({file_name})")
            # חייב להתאים ל-``_make_scope_id`` בוובאפ בדיוק — ולכן הפונקציה הקנונית.
            scope_id = make_scope_id(uid, file_name)
            target = build_note_target(file_id=new_file_id, scope_id=scope_id, file_name=file_name)
            dup_query = {"user_id": uid, "scope_id": scope_id} if scope_id else {"user_id": uid, "file_id": new_file_id}

        # שעון אחד לרשומה — ראו ההערה ב-``_restore_bookmarks``.
        now = datetime.now(timezone.utc)
        doc = _restored_note_doc(note, kind="file", target=target, user_id=uid, now=now)
        # בדיקת כפילות — דלג אם כבר קיימת פתקית עם אותו תוכן על אותו קובץ
        if self._content_duplicate(raw_db, dup_query, doc):
            return None
        # תקרת המשתמש חלה על כל הפתקים, כמו ב-``create_note``; עד דצמבר 2026 השחזור לא בדק אותה לפתקי קבצים.
        self._quota_check(self._count_notes(raw_db, active_notes_filter(uid)), MAX_NOTES_PER_USER, note, "בחשבון")
        # אין אינדקס שם ייחודי על פתקי קבצים: אותו שם על קובץ הוא פתק נוסף, לא התנגשות (``ONE_TITLE_PER_BOARD_INDEX``).
        return self._insert_restored_note(raw_db, doc, errors, title_taken=False, where="")

    #: סיבות הסירוב של ``note_threads.restore_threads``, כפי שהן נכתבות בסיכום השחזור.
    _THREAD_REFUSALS = {
        "too_many_comments": "יותר תגובות מהתקרה",
        "thread_too_long": "ארוך מהתקרה",
        "write_failed": "הכתיבה נכשלה",
        "duplicate_backup_id": "מופיע בגיבוי פעמיים",
    }

    def _restore_note_threads(
        self, raw_db, user_id: int, note: Dict, note_id: Any, errors: List[str], *, existing_note: bool = False
    ) -> int:
        """כותב לפתק את שרשורי התגובות שלו מהגיבוי (``threads``). מחזיר כמה שרשורים נכתבו.

        הכתיבה עצמה ב-``note_threads.restore_threads`` — הכותב היחיד של האוסף
        (``tests/test_note_threads_single_writer.py``) — שבונה כל שרשור מחדש ובודק אותו. שרשור שנדחה נכנס
        לסיכום עם הסיבה, ולא נחתך.

        ``existing_note=True`` — הפתק כבר היה בחשבון, לפי הזהות שלו: ``restore_threads`` כותב רק שרשורים שאינם
        עליו עדיין (לפי הזהות של כל שרשור), וכך שחזור שנקטע באמצע, או שחזור חוזר, משלים את מה שחסר בלי להכפיל.
        פתק שדולג בכפילות של גוף (גיבוי ישן, בלי זהות) אינו מגיע לכאן: אי אפשר לדעת אילו שרשורים כבר עליו.
        """
        threads = note.get("threads")
        if threads is None:
            return 0
        import note_threads as nt

        label = self._note_label(note)
        canonical_id = str(note_id)
        if not nt.is_canonical_note_id(canonical_id):
            # ``insert_one`` של pymongo מחזיר ObjectId, ש-``str`` שלו תמיד קנוני — זה לא אמור לקרות.
            logger.warning("restore: a restored note has a non-canonical id; its threads are not restored")
            errors.append(f"שרשורי התגובות של הפתק '{label}' לא שוחזרו")
            return 0
        result = nt.restore_threads(
            raw_db[nt.NOTE_THREADS_COLLECTION], user_id=int(user_id), note_id=canonical_id, threads=threads,
            existing_note=existing_note,
        )
        refused = list(result.get("refused") or [])
        if refused:
            reasons = sorted({self._THREAD_REFUSALS.get(code, "רשומה פגומה") for code in refused})
            errors.append(
                f"{len(refused)} שרשורי תגובות של הפתק '{label}' לא שוחזרו ({', '.join(reasons)})"
            )
        return int(result.get("restored") or 0)

    @staticmethod
    def _known_note_identities(raw_db, user_id: int) -> Dict[str, Any]:
        """הזהויות של הפתקים שכבר בחשבון ← ה-``_id`` שלהם — שאילתה אחת, עם היטלה של שני שדות.

        לכל פתק שני מפתחות: ה-``_id`` שלו כמחרוזת (שחזור לאותו חשבון, כשהפתק המקורי עוד קיים) ו-``restored_from``
        (פתק שכבר שוחזר). שאילתה לכל פתק בגיבוי הייתה עבודה שגדלה במכפלה של מספר הפתקים בגיבוי ובחשבון (R8).
        """
        known: Dict[str, Any] = {}
        for doc in raw_db.sticky_notes.find({"user_id": int(user_id)}, {"restored_from": 1}):
            known[str(doc.get("_id"))] = doc.get("_id")
            if isinstance(doc.get("restored_from"), str):
                known[doc["restored_from"]] = doc.get("_id")
        return known

    def _restore_sticky_notes(
        self, user_id: int, notes: List[Any], errors: List[str], *, stats: Optional[Dict[str, int]] = None
    ) -> int:
        """משחזר פתקיות (best-effort). מחזיר כמה פתקים נכתבו.

        כל פתק משוחזר ליעד שלו — ארכיון, לוח, קובץ בריפו, קובץ — ועובר את ``_restored_note_doc``, הבונה
        היחיד. **שום פתק לא נעלם בשקט:** כל פתק שלא נכתב, מכל סיבה חוץ מכפילות, נכנס ל-``errors`` עם הסיבה.
        ``stats["note_threads"]``, כשהקורא מעביר מילון, הוא כמה שרשורי תגובות נכתבו.

        **רשימת הריפואים הממוררים נקראת פעם אחת**, בפתק הריפו הראשון, ולא לכל פתק. קריאה שנכשלה (``None``)
        אינה "אין ריפואים" — כל פתקי הריפו מדולגים, עם שורה אחת בסיכום (כשל בדיקה נסגר).

        **פתק שכבר בחשבון מזוהה לפי הזהות שלו** (``backup_id`` ← ``restored_from``, ``_backup_identity``), בשאילתה
        אחת לפני הלולאה (``_known_note_identities``): הפתק המקורי שעוד קיים, או פתק שכבר שוחזר ממנו. פתק כזה אינו
        נכתב שוב, אבל השרשורים שחסרים עליו כן — שחזור שנקטע, או ששרשור בו נכשל, נשלם בהרצה החוזרת. פתק מגיבוי ישן,
        בלי זהות, נבדק בכפילות של גוף על אותו יעד (``_content_duplicate``), כמו תמיד. זהות שחוזרת בתוך הגיבוי עצמו
        היא רשומה פגומה: הפתק השני אינו נכתב, ונכנס לסיכום.

        כל הבדיקות האלה — זהות, כפילות גוף, תקרות — הן קריאה ואז כתיבה. הן נכונות כי אין שני שחזורים מקבילים
        לאותו משתמש — ראו ``restore_user_data``.
        """
        from sticky_notes_target import mirrored_repo_names

        count = 0
        threads_restored = 0
        # פתקי לוח ששוחזרו והיו נעוצים לעמוד הקבצים — הנעיצות מוחלות אחרי הלולאה, לפי
        # סדר הנעיצה (``_restore_files_page_pins``).
        pins: List[Any] = []
        not_mirrored: Dict[str, int] = {}
        mirrors_unknown = 0
        try:
            raw_db = getattr(self.db, "db", None)
            if raw_db is None:
                return 0
            uid = int(user_id)
            # גיבוי ישן: פתקי קבצים בלי שם — שאילתה אחת לכולם, לפני הלולאה (``_restore_file_note``).
            legacy_ids = [
                str(note.get("file_id") or "")
                for note in notes
                if isinstance(note, dict) and _note_kind(note) == "file"
                and not (isinstance(note.get("file_name"), str) and note.get("file_name"))
            ]
            legacy_files: Dict[str, tuple] = {}
            if legacy_ids:
                try:
                    legacy_files = _resolve_note_files(raw_db, uid, legacy_ids)
                except PyMongoError:
                    # כל אחד מהפתקים האלה ייכנס לסיכום בשורה משלו ("לא מצאתי את הקובץ לפי המזהה"); השורה הזו אומרת למה.
                    logger.warning("restore: resolving the files of notes from an old backup failed", exc_info=True)
                    errors.append("לא הצלחתי לחפש לפי המזהה את הקבצים של פתקים מגיבוי ישן")
            known = self._known_note_identities(raw_db, uid) if any(
                isinstance(note, dict) and _backup_identity(note) for note in notes
            ) else {}
            mirrored: Optional[Set[str]] = None
            mirrored_read = False
            # הזהויות שכבר הופיעו **בגיבוי הזה** — כדי להבדיל בין "כבר בחשבון" (``known``) לבין רשומה שחוזרת בקלט.
            seen_identities: Set[str] = set()
            for note in notes:
                try:
                    if not isinstance(note, dict):
                        errors.append("דילגתי על רשומת פתק פגומה בגיבוי")
                        continue
                    identity = _backup_identity(note)
                    if identity:
                        if identity in seen_identities:
                            # הייצוא כותב כל ``_id`` פעם אחת. בלי הבדיקה הפתק השני היה נבלע בשקט, והשרשורים שלו
                            # היו נכתבים על הפתק הראשון — כאילו שניהם אותו פתק.
                            errors.append(
                                f"דילגתי על הפתק '{self._note_label(note)}': המזהה שלו מופיע בגיבוי יותר מפעם אחת"
                            )
                            continue
                        seen_identities.add(identity)
                    if identity and identity in known:
                        threads_restored += self._restore_note_threads(
                            raw_db, uid, note, known[identity], errors, existing_note=True
                        )
                        continue
                    kind = _note_kind(note)
                    if kind == "archive":
                        inserted_id = self._restore_archive_note(raw_db, uid, note, errors)
                    elif kind == "board":
                        inserted_id = self._restore_board_note(raw_db, uid, note, errors, pins)
                    elif kind == "repo":
                        if not mirrored_read:
                            mirrored = mirrored_repo_names(raw_db)
                            mirrored_read = True
                        if mirrored is None:
                            mirrors_unknown += 1
                            continue
                        inserted_id = self._restore_repo_note(raw_db, uid, note, errors, mirrored)
                    elif kind == "file":
                        inserted_id = self._restore_file_note(raw_db, uid, note, errors, legacy_files)
                    else:
                        errors.append(f"דילגתי על הפתק '{self._note_label(note)}': בגיבוי אין לאן הוא שייך")
                        continue
                except _RepoNotMirrored as exc:
                    not_mirrored[exc.repo_name] = not_mirrored.get(exc.repo_name, 0) + 1
                    continue
                except _NoteRestoreSkipped as exc:
                    errors.append(str(exc))
                    continue
                except Exception:
                    try:
                        logger.exception("שגיאה בשחזור פתקית (פריט בודד)", exc_info=True)
                    except Exception:
                        pass
                    label = self._note_label(note) if isinstance(note, dict) else ""
                    errors.append(f"שגיאה בשחזור הפתק '{label}'" if label else "שגיאה בשחזור פתקית")
                    continue
                if inserted_id is None:
                    continue  # אותו פתק כבר קיים (גיבוי ישן, לפי הגוף) — שחזור חוזר אינו מכפיל
                count += 1
                if identity:
                    known[identity] = inserted_id
                try:
                    threads_restored += self._restore_note_threads(raw_db, uid, note, inserted_id, errors)
                except Exception:
                    # הפתק עצמו כבר נכתב ונספר. כשל כאן הוא באג, והוא נרשם עם ה-traceback ובשורה משלו —
                    # ולא תחת "שגיאה בשחזור פתקית", שהייתה מתארת פתק שלא נכתב.
                    logger.exception("restore: restoring the threads of a restored note failed")
                    errors.append(f"שרשורי התגובות של הפתק '{self._note_label(note)}' לא שוחזרו")
            for repo_name, skipped in sorted(not_mirrored.items()):
                errors.append(
                    f"דילגתי על {_notes_phrase(skipped)} על קבצים בריפו {repo_name}: הריפו אינו ממורר כאן"
                )
            if mirrors_unknown:
                errors.append(
                    f"דילגתי על {_notes_phrase(mirrors_unknown)} על קבצים בריפו: "
                    "לא הצלחתי לבדוק אילו ריפואים ממוררים כאן"
                )
            if pins:
                self._restore_files_page_pins(raw_db, user_id, pins, errors)
        except Exception:
            try:
                logger.exception("שגיאה בשחזור פתקיות", exc_info=True)
            except Exception:
                pass
            errors.append("שגיאה בשחזור פתקיות")

        if stats is not None:
            stats["note_threads"] = threads_restored
        return count

    def _restore_preferences(self, user_id: int, prefs: Dict[str, Any], errors: List[str]) -> bool:
        """משחזר העדפות משתמש."""
        try:
            raw_db = getattr(self.db, "db", None)
            if raw_db is None:
                return False
            # הסר שדות שלא צריך לדרוס
            prefs.pop("_id", None)
            prefs.pop("user_id", None)
            updates = _sanitize_user_preferences(prefs)
            if not updates:
                return False
            raw_db.user_preferences.update_one({"user_id": user_id}, {"$set": updates}, upsert=True)
            return True
        except Exception as e:
            try:
                logger.exception("שגיאה בשחזור העדפות", exc_info=True)
            except Exception:
                pass
            errors.append("שגיאה בשחזור העדפות")
            return False

    def _restore_drive_prefs(self, user_id: int, prefs: Dict[str, Any], errors: List[str]) -> bool:
        """משחזר מהעדפות ה-Drive רק את מה שהמשתמש בחר: התדירות, והמינימום לשמירה. מחזיר ``True`` כשמשהו מהם נכתב.

        כל השאר — זמני הגיבויים, המועד הבא, התיקייה ב-Drive, הסימון שהחיבור נדחה — מתאר את החשבון שממנו יצא הגיבוי ולא את זה שמשחזרים אליו. עד דצמבר 2026 ההעדפות נכתבו כמו שהן: חשבון שלא מחובר ל-Drive קיבל תדירות פעילה, והגיבוי שלו נכשל ונוסה שוב בלי סוף, ו"גיבוי אחרון" הציג תאריך מהחשבון המקורי.

        - **התדירות** נכתבת דרך ``write_drive_schedule``, כמו בחירה במסך: רק לחשבון מחובר, ועם מועד חדש. "כבוי" אינו משוחזר: גם ניתוק כותב אותו, ושחזור שלו היה מכבה בשקט גיבוי שפועל בחשבון.
        - **המינימום** נכתב רק כשהוא תקין (``is_valid_keep``).

        השחזור כותב להעדפות של הוובאפ בלבד — שחזור שרץ בוובאפ לא נוגע בתזמון של הבוט.
        """
        from webapp.backup_scheduler import SCHEDULE_INTERVALS, write_drive_schedule

        restored = False
        schedule_key = prefs.get("schedule_key")
        if isinstance(schedule_key, str) and schedule_key in SCHEDULE_INTERVALS:
            try:
                if write_drive_schedule(self.db, user_id, schedule_key):
                    restored = True
                else:
                    errors.append("תדירות הגיבוי ל-Drive לא שוחזרה, כי החשבון הזה לא מחובר ל-Google Drive")
            except PyMongoError:
                logger.exception("שגיאה בשחזור תדירות הגיבוי ל-Drive")
                errors.append("שגיאה בשחזור תדירות הגיבוי ל-Drive")
        keep = prefs.get(KEEP_PREFS_KEY)
        if is_valid_keep(keep):
            # save_drive_prefs אינו זורק בכשל מסד — הוא מחזיר False
            if self.db.save_drive_prefs(user_id, {KEEP_PREFS_KEY: keep}, owner=DRIVE_OWNER_WEBAPP):
                restored = True
            else:
                errors.append('שגיאה בשחזור הבחירה "לשמור לפחות" של הגיבוי ל-Drive')
        return restored

    # ================================================================
    #  עזרים
    # ================================================================
    @staticmethod
    def _read_json_from_zip(
        zf: zipfile.ZipFile,
        path: str,
        errors: List[str],
        *,
        budget: "_ZipReadBudget",
    ) -> Any:
        """קורא וממיר קובץ JSON מתוך ה-ZIP."""
        try:
            raw = _read_zip_member_bytes_limited(
                zf, path, max_bytes=MAX_SINGLE_FILE_SIZE, budget=budget
            )
            return json.loads(raw)
        except KeyError:
            # קובץ לא קיים — לא שגיאה קריטית
            return None
        except Exception as e:
            try:
                logger.exception("שגיאה בקריאת JSON מהגיבוי: %s", path, exc_info=True)
            except Exception:
                pass
            errors.append(f"שגיאה בקריאת {path}")
            return None


# ==================== פונקציות עזר ====================


def _read_sorted(cursor: Any, field: str, direction: int, *, limit: int) -> List[Any]:
    """קורא מה-cursor עד ``limit`` מסמכים, ממוינים לפי ``field``. כל כשל עולה. דמות בדיקה שמחזירה רשימה במקום cursor נחתכת בלי מיון."""
    if isinstance(cursor, list):
        return cursor[:limit]
    return list(cursor.sort([(field, direction)]).limit(limit))


def _to_json(obj: Any) -> str:
    """המרה ל-JSON עם תמיכה ב-datetime ו-ObjectId.

    רשימה סגורה של טיפוסים מותרים — כל טיפוס לא מוכר יגרום ל-TypeError
    כדי לזהות נתונים פגומים מוקדם ולא לייצר גיבויים שקטים אבל שבורים.
    """
    # טיפוסים מוכרים שיש להמיר במפורש
    try:
        from bson import ObjectId as BsonObjectId

        _bson_types = (BsonObjectId,)
    except Exception:
        _bson_types = ()

    def _default(o):
        if isinstance(o, datetime):
            return o.isoformat()
        if _bson_types and isinstance(o, _bson_types):
            return str(o)
        # bytes — הודעה ברורה
        if isinstance(o, bytes):
            raise TypeError(
                f"bytes object found in backup data (len={len(o)}). "
                "Ensure all content is decoded to str before export."
            )
        raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")

    return json.dumps(obj, ensure_ascii=False, indent=2, default=_default)


def _dt_to_str(dt) -> Optional[str]:
    """ממיר datetime למחרוזת ISO, או מחזיר None."""
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt.isoformat()
    return str(dt)


def _str_to_dt(value) -> Optional[datetime]:
    """מפרש חותמת זמן שנקראה מקובץ גיבוי. ההפוכה של ``_dt_to_str``.

    הגיבוי הוא קלט חיצוני — המשתמש מעלה את ה-ZIP ואפשר לערוך אותו ביד —
    ולכן כל טיפוס שאינו ``datetime`` או מחרוזת תקינה מוחזר כ-``None``.
    ``None`` שקול בדיוק להתנהגות שלפני התיקון, כך שגיבוי ישן או פגום
    מתנהג כמו קודם במקום להפיל את השחזור.

    הפענוח עצמו ב-``file_dates.parse_backup_time`` — המקום היחיד שמפרש זמן מגיבוי, גם בשביל שחזור השרשורים
    (``note_threads``). עד דצמבר 2026 היו כאן ושם שני עותקים, ושניהם זרקו ``OverflowError`` על זמן שההמרה
    ל-UTC מוציאה מטווח השנים. העתק מקומי של כלל הוא בדיוק הדפוס שתועד ב-issue #3307.
    """
    return parse_backup_time(value)


def _backup_ref(value: Any) -> str:
    """מזהה שרשומה בגיבוי מפנה אליו (``id`` של אוסף, ``_collection_id`` של פריט) — המחרוזת כמו שהיא, או ``""`` כשאינה
    מחרוזת או שאין בה אלא רווחים (מזהה כזה אינו מזהה, ושני אוספים עם "  " היו נראים כאותו אחד).

    הייצוא כותב מזהים כמחרוזות. ערך אחר הגיע מעריכה ידנית, ומשמש כאן כמפתח במילון ובקבוצה — ושם ערך שאינו
    hashable (רשימה) זורק ``TypeError`` במקום "לא נמצא", מחוץ ל-``try`` של כל רשומה, ומפיל את שאר השחזור
    (``external-input-isinstance`` §7). לכן הבדיקה כאן, בכניסה, ולא בכל שימוש.
    """
    return value if isinstance(value, str) and value.strip() else ""


def _backup_list(data: Dict[str, Any], key: str, errors: List[str], message: str) -> List[Any]:
    """הרשימה שתחת ``key`` בקובץ מטא-דאטה מהגיבוי. חסרה ← ריקה; קיימת ואינה רשימה ← ריקה, ו-``message`` לסיכום.

    בלי הבדיקה, ``for`` על ערך כזה זורק מחוץ ל-``try`` של כל רשומה ומפיל את כל שאר השחזור.
    """
    value = data.get(key)
    if value is None and key not in data:
        return []
    if not isinstance(value, list):
        errors.append(message)
        return []
    return value


def _folder_names(raw: Any) -> Set[str]:
    """שמות התיקיות של אוסף, כמו ש-``create_folder`` שומר אותם (``strip``)."""
    if not isinstance(raw, list):
        return set()
    return {
        folder["name"].strip()
        for folder in raw
        if isinstance(folder, dict) and isinstance(folder.get("name"), str) and folder["name"].strip()
    }


def _restored_collection_items(
    mgr: Any, items: List[Dict[str, Any]], *, folders: Set[str], is_workspace: bool
) -> tuple:
    """הפריטים של אוסף אחד מהגיבוי, בצורה ש-``add_items`` מקבל — ``(פריטים, כמה_לשורש, כמה_בלי_תגיות, כמה_פגומים)``.

    כל ערך הוא קלט חיצוני, ונבדק לפני שהוא עובר: **תיקייה** רק אם היא קיימת באוסף (``folders``), אחרת
    הפריט חוזר לשורש; **תגיות** דרך הבדיקה של ``add_items`` עצמו (``_validate_tags``) — פסולות ← השדה נשמט, במקום
    ש-``add_items`` יזרוק על כל הפריטים של האוסף יחד, כמו שקרה עד היום. בלי השדה ``add_items`` אינו נוגע בתגיות: פריט
    חדש נוסף בלי תגיות, ופריט שכבר היה באוסף שומר את התגיות שלו; **נעיצה** רק
    ``True`` מפורש; **סדר** רק מספר שלם או ``None``; **מצב עבודה** רק בשולחן העבודה, שם בלבד יש לו משמעות.
    פריט בלי שם קובץ אינו נכתב, ונספר ב"פגומים" — הקורא מדווח עליו.
    """
    out: List[Dict[str, Any]] = []
    to_root = 0
    without_tags = 0
    malformed = 0
    for item in items:
        file_name = item.get("file_name")
        if not isinstance(file_name, str) or not file_name.strip():
            malformed += 1
            continue
        entry: Dict[str, Any] = {
            "source": item.get("source", "regular"),
            "file_name": file_name,
            "note": item.get("note", "") if isinstance(item.get("note", ""), str) else "",
        }
        folder = item.get("folder")
        if isinstance(folder, str) and folder.strip():
            if folder.strip() in folders:
                entry["folder"] = folder.strip()
            else:
                to_root += 1
        tags = item.get("tags")
        if tags is not None:
            # ``_validate_tags`` הוא הבדיקה ש-``add_items`` מריץ על כל פריט — כאן היא רצה לפני, פריט-פריט.
            valid, _reason = mgr._validate_tags(tags)
            if valid:
                entry["tags"] = list(tags)
            else:
                without_tags += 1
        if "pinned" in item:
            entry["pinned"] = item.get("pinned") is True
        # ``None`` מגיבוי הוא "אין סדר מותאם", ונכנס כמו שהוא — כך פריט שכבר קיים ביעד מקבל את מה שהיה בגיבוי.
        # מפתח שחסר (גיבוי ישן) אינו נוגע בסדר שביעד.
        order = item.get("custom_order")
        if "custom_order" in item and (order is None or (isinstance(order, int) and not isinstance(order, bool))):
            entry["custom_order"] = order
        if is_workspace and "workspace_state" in item:
            # ``add_items`` מנרמל את הערך (``_normalize_workspace_state``) — ערך פסול הופך לברירת המחדל.
            entry["workspace_state"] = item.get("workspace_state")
        out.append(entry)
    return out, to_root, without_tags, malformed


class _NoteRestoreSkipped(Exception):
    """פתק מהגיבוי שלא נכתב, מסיבה שהמשתמש צריך לדעת. ``str`` שלה הוא השורה שנכנסת לסיכום השחזור.

    הטקסט נבנה רק במקומות שזורקים אותה כאן, מנתוני הגיבוי של המשתמש עצמו — לא מטקסט של חריגה אחרת.
    """


class _RepoNotMirrored(Exception):
    """פתק על קובץ בריפו שאינו ממורר בחשבון שמשחזרים אליו. ``_restore_sticky_notes`` מסכם אותם לפי ריפו."""

    def __init__(self, repo_name: str) -> None:
        super().__init__(repo_name)
        self.repo_name = repo_name


def _notes_phrase(count: int) -> str:
    """"פתק אחד" / "3 פתקים" — לשורות הסיכום."""
    return "פתק אחד" if count == 1 else f"{count} פתקים"


def _note_kind(note: Dict[str, Any]) -> str:
    """לאיזה יעד פתק מהגיבוי שייך — ``archive``, ``board``, ``repo``, ``file`` — או ``""`` כשאין לו יעד.

    הסדר הוא סדר העדיפות של השחזור: פתק ארכיון אינו נושא אף שדה יעד אחר (``archive_note_update`` מוחק
    אותם), ופתק לוח מזוהה גם לפי ``board_name`` לבדו — זה מה שהייצוא מוסיף, כי ה-``_id`` של הלוח אינו
    תקף בחשבון אחר. שדה ריק אינו יעד.
    """
    if note.get("archived_at"):
        return "archive"
    if note.get("board_id") or note.get("board_name"):
        return "board"
    if note.get("repo_name") or note.get("repo_path"):
        return "repo"
    if note.get("file_name") or note.get("file_id"):
        return "file"
    return ""


#: אורך מרבי של ``backup_id`` שנקרא מגיבוי. ``str(ObjectId)`` הוא 24 תווים; התקרה רק חוסמת ערך ערוך.
_BACKUP_ID_MAX_CHARS = 64


def _backup_identity(note: Dict[str, Any]) -> Optional[str]:
    """הזהות של פתק בגיבוי — ``backup_id``, ה-``_id`` שלו בחשבון שממנו גובה — או ``None`` (גיבוי ישן, או ערך פגום).

    קלט חיצוני: רק מחרוזת לא ריקה ועד :data:`_BACKUP_ID_MAX_CHARS` תווים. היא נשמרת על הפתק המשוחזר
    כ-``restored_from`` (``_restored_note_doc``), ולפיה ``_restore_sticky_notes`` יודע שפתק כבר בחשבון.
    """
    value = note.get("backup_id")
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if 0 < len(value) <= _BACKUP_ID_MAX_CHARS else None


def _resolve_note_files(raw_db: Any, user_id: int, file_ids: List[str]) -> Dict[str, tuple]:
    """``file_id`` של פתק ← ``(שם הקובץ, FILE_SOURCE_REGULAR או FILE_SOURCE_LARGE)``, לפי מסמכי הקבצים של המשתמש.

    **שאילתה אחת לכל אוסף**, עם היטלה של השם בלבד — לא שאילתה לכל פתק (R8). ``code_snippets`` קודם,
    ו-``large_files`` רק למזהים שלא נמצאו שם: מזהה הוא ObjectId, ולכן הוא יושב באחד מהם לכל היותר. החיפוש
    הוא לפי ``_id`` **בלי** ``is_active``, כי מה שנדרש הוא השם — והשם של גרסה ישנה, או של קובץ גדול שהבוט
    העלה מחדש (``save_large_file`` מוחק ומכניס, כלומר ``_id`` חדש), הוא השם של אותו קובץ.

    מזהה שאינו ObjectId חוקי אינו נשאל. **כשל מסד עולה לקורא**: בייצוא הוא מכשיל את הגיבוי (פתק בלי שם קובץ
    היה נעלם בשחזור), ובשחזור הקורא מדווח עליו (``_restore_sticky_notes``).
    """
    try:
        from bson import ObjectId
        from bson.errors import InvalidId
    except Exception:  # pragma: no cover - סביבת stub בלי bson
        return {}
    by_oid: Dict[Any, str] = {}
    for fid in file_ids:
        if not fid:
            continue
        try:
            by_oid[ObjectId(fid)] = fid
        except (InvalidId, TypeError):
            continue
    found: Dict[str, tuple] = {}
    for coll_name, source in (("code_snippets", FILE_SOURCE_REGULAR), ("large_files", FILE_SOURCE_LARGE)):
        pending = [oid for oid, fid in by_oid.items() if fid not in found]
        coll = getattr(raw_db, coll_name, None)
        if not pending or coll is None:
            continue
        for doc in coll.find({"_id": {"$in": pending}, "user_id": int(user_id)}, {"file_name": 1}):
            name = doc.get("file_name") if isinstance(doc, dict) else None
            fid = by_oid.get(doc.get("_id")) if isinstance(doc, dict) else None
            if fid and isinstance(name, str) and name:
                found[fid] = (name, source)
    return found


def _restored_note_content(note: Dict[str, Any]) -> str:
    """התוכן של פתק מהגיבוי — אותו כלל של ``_note_content_from_request`` בוובאפ: ``None`` הוא ריק, וכל מה
    שאינו מחרוזת, או ארוך מ-``MAX_NOTE_CHARS``, **נדחה ולא נחתך** (``_NoteRestoreSkipped``).

    עד דצמבר 2026 הערך נכתב כמו שהוא, וגיבוי ערוך יכול היה להכניס למסד תוכן שאינו טקסט.
    """
    from sticky_notes_target import MAX_NOTE_CHARS, note_label

    content = note.get("content")
    if content is None:
        return ""
    if not isinstance(content, str):
        raise _NoteRestoreSkipped("דילגתי על פתק: התוכן שלו בגיבוי אינו טקסט")
    if len(content) > MAX_NOTE_CHARS:
        raise _NoteRestoreSkipped(
            f"דילגתי על הפתק '{note_label(note)}': התוכן ארוך מ-{MAX_NOTE_CHARS:,} תווים"
        )
    return content


def _restored_board_mode(value: Any) -> str:
    """מצב של פתק לוח או ריפו מהגיבוי — רק ``surface`` / ``screen``; כל ערך אחר הוא ברירת המחדל.

    לא ``normalize_mode`` לבד: הוא מקבל גם ``anchored``, ששמור לפתקי קבצים — ופתק לוח במצב הזה היה מחשב את
    מקומו מול עוגן שאינו קיים (``BOARD_NOTE_MODES``).
    """
    from sticky_notes_target import DEFAULT_BOARD_MODE, is_valid_board_mode, normalize_mode

    return normalize_mode(value) if is_valid_board_mode(value) else DEFAULT_BOARD_MODE


def _restored_note_doc(
    note: Dict[str, Any], *, kind: str, target: Dict[str, Any], user_id: int, now: datetime
) -> Dict[str, Any]:
    """המסמך של פתק משוחזר — **הבונה היחיד**, לארבעת סוגי היעד.

    עד דצמבר 2026 כל אחד משלושת מסלולי השחזור (קובץ, לוח, ארכיון) בנה את המסמך ביד ובחר בעצמו אילו שדות
    להעתיק — ורק הארכיון זכר את השם (``derived-field-added-to-one-writer``). כאן השדות המשותפים נכתבים
    פעם אחת, וכל סוג מוסיף רק את שלו. ``tests/test_personal_backup_note_fields.py`` משווה את המפתחות שיוצאים
    מכאן, לכל סוג, למפתחות שמסלולי היצירה בוובאפ וב-MCP כותבים — ונופל על שדה חדש שנשכח כאן.

    כל ערך מהגיבוי הוא קלט חיצוני, ועובר את הכלל שחל עליו בכתיבה הרגילה: שם (``normalize_note_title``, וריק
    אינו נכתב בכלל), צבע, גודל ומיקום (``note_size_fields`` / ``note_position_fields``), מצב, שורות ועוגן.
    שדות היעד (``target``) נבנו כבר ב-``build_note_target``.
    """
    from sticky_notes_target import (
        DECISION_STAMP_FIELD,
        DECISION_STAMP_SEEN_FIELD,
        decision_stamp_restored_fields,
        normalize_note_anchor,
        normalize_note_line,
        normalize_note_title,
        note_position_fields,
        note_size_fields,
        resolve_note_color,
    )

    title = normalize_note_title(note.get("title"))
    doc: Dict[str, Any] = {
        "user_id": int(user_id),
        "content": _restored_note_content(note),
        # ריק ← השדה כלל אינו נכתב, כמו בכל מסלול שכותב שם (האינדקס הייחודי מסנן על ``$exists``)
        **({"title": title} if title else {}),
        "color": resolve_note_color(note.get("color")),
        **note_size_fields(note.get("width"), note.get("height")),
        "created_at": _str_to_dt(note.get("created_at")) or now,
        "updated_at": _str_to_dt(note.get("updated_at")) or now,
    }
    if kind == "archive":
        # בארכיון אין משטח: הפתק מוצג ככרטיס, ולכן אין לו מיקום והוא אינו ממוזער. ואין בו החותמת "הוחלט בלעדיך":
        # ההעברה לארכיון מוחקת אותה (``archive_note_update``), ופתק ארכיון בגיבוי שנושא אותה נערך ביד.
        doc["is_minimized"] = False
    else:
        doc["is_minimized"] = note.get("is_minimized") is True
        doc.update(note_position_fields(note.get("position_x"), note.get("position_y")))
        # החותמת ו"נראתה" עוברים עם הפתק, ורק במצב חוקי (``decision_stamp_restored_fields``).
        doc.update(decision_stamp_restored_fields(
            _str_to_dt(note.get(DECISION_STAMP_FIELD)), _str_to_dt(note.get(DECISION_STAMP_SEEN_FIELD))
        ))
    if kind in ("board", "repo"):
        doc["mode"] = _restored_board_mode(note.get("mode"))
    if kind == "file":
        doc.update(
            line_start=normalize_note_line(note.get("line_start")),
            line_end=normalize_note_line(note.get("line_end")),
            anchor_id=normalize_note_anchor(note.get("anchor_id")),
            anchor_text=normalize_note_anchor(note.get("anchor_text")),
        )
    identity = _backup_identity(note)
    if identity:
        # הזהות של הפתק שממנו שוחזר — רק השחזור כותב וקורא אותה (``_restore_sticky_notes``).
        doc["restored_from"] = identity
    doc.update(target)
    return doc


def _text_field(doc: Dict[str, Any], field: str, file_name: str) -> str:
    """תוכן הקובץ לכתיבה ל-ZIP: מחרוזת, או ריק כשהשדה חסר. כל טיפוס אחר זורק.

    אותה מדיניות של ``_to_json``: רשימה סגורה, כדי לזהות נתון פגום בזמן הייצוא ולא לייצר גיבוי שקט אבל שבור. עד כאן ערך שאינו מחרוזת עבר ``str()``, וקובץ שנשמר כ-``bytes`` היה נכתב לגיבוי כטקסט ``b'...'``. ב-17.10.2026 כל ``code`` פעיל ב-``code_snippets`` וכל ``content`` פעיל ב-``large_files`` היו מחרוזות, כך שזו רשת ביטחון ולא מקרה חי.
    """
    value = doc.get(field, "")
    if not isinstance(value, str):
        raise TypeError(f"{field} of {file_name!r} is {type(value).__name__}, not str")
    return value


def _safe_zip_path(path: str) -> str:
    """מנקה נתיב ZIP מתווים מסוכנים."""
    # מנע path traversal
    clean = path.replace("\\", "/")
    parts = [p for p in clean.split("/") if p and p != ".."]
    return "/".join(parts)


class _ZipReadBudget:
    """מונה bytes לא-דחוסים שנקראים בפועל (הגנה מפני zip bombs)."""

    def __init__(self, max_total_bytes: int) -> None:
        self.max_total_bytes = int(max_total_bytes or 0)
        self.total_bytes = 0

    def add(self, n: int) -> None:
        try:
            inc = int(n or 0)
        except Exception:
            inc = 0
        if inc <= 0:
            return
        self.total_bytes += inc
        if self.max_total_bytes > 0 and self.total_bytes > self.max_total_bytes:
            raise ValueError("חריגה ממגבלת גודל לא-דחוס בשחזור")


def _read_zip_member_bytes_limited(
    zf: zipfile.ZipFile,
    path: str,
    *,
    max_bytes: int,
    budget: _ZipReadBudget,
) -> bytes:
    """קריאה בטוחה של member מה-ZIP עם מגבלת גודל ובאדג'ט מצטבר.

    לא סומך על file_size מה-header (שיכול להיות שקרי), אלא סופר bytes בפועל בזמן קריאה.
    """
    safe_path = _safe_zip_path(path)
    max_b = int(max_bytes or 0)
    if max_b <= 0:
        raise ValueError("max_bytes לא תקין")

    out = bytearray()
    with zf.open(safe_path, "r") as fp:
        while True:
            chunk = fp.read(64 * 1024)
            if not chunk:
                break
            budget.add(len(chunk))
            out.extend(chunk)
            if len(out) > max_b:
                raise ValueError("קובץ גדול מדי בשחזור")
    return bytes(out)


def _metadata_equivalent(existing: Dict[str, Any], meta: Dict[str, Any], *, default_lang: str = "text") -> bool:
    """השוואת מטאדאטה בסיסית (שפה/תיאור/תגיות) כדי להחליט אם לדלג על כתיבה."""
    try:
        existing_lang = str(existing.get("programming_language", "") or "")
    except Exception:
        existing_lang = ""
    try:
        # שמור סימטריה: אם המפתח קיים במטאדאטה — אל תכפה default על מחרוזת ריקה.
        # זה מונע "שכתוב" מיותר כאשר גם בקיים וגם בגיבוי הערך ריק ("").
        if "programming_language" in meta:
            desired_lang = str(meta.get("programming_language") or "")
        else:
            desired_lang = str(default_lang)
    except Exception:
        desired_lang = str(default_lang)
    try:
        existing_desc = str(existing.get("description", "") or "")
    except Exception:
        existing_desc = ""
    try:
        desired_desc = str(meta.get("description", "") or "")
    except Exception:
        desired_desc = ""
    try:
        existing_tags = sorted(list(existing.get("tags") or []))
    except Exception:
        existing_tags = []
    try:
        desired_tags = sorted(list(meta.get("tags") or []))
    except Exception:
        desired_tags = []
    return existing_lang == desired_lang and existing_desc == desired_desc and existing_tags == desired_tags


def _restore_programming_language(meta: Dict[str, Any], *, default_lang: str = "text") -> str:
    """שחזור programming_language בצורה נאמנה לגיבוי.

    - אם המפתח קיים במטאדאטה, נשמר הערך כפי שהוא (כולל מחרוזת ריקה).
    - אם המפתח חסר (גיבוי ישן/חלקי), נשתמש ב-default.
    """
    try:
        if "programming_language" in meta:
            return str(meta.get("programming_language") or "")
        return str(default_lang)
    except Exception:
        return str(default_lang)


def _sanitize_user_preferences(prefs: Dict[str, Any]) -> Dict[str, Any]:
    """מסנן העדפות משתמש לפי allowlist כדי למנוע הזרקת שדות לא צפויים."""
    if not isinstance(prefs, dict) or not prefs:
        return {}

    updates: Dict[str, Any] = {}

    # attention_settings.* — מיושר ללוגיקה ב-settings_routes.py
    att = prefs.get("attention_settings")
    if isinstance(att, dict):
        allowed = USER_PREFERENCES_ALLOWLIST.get("attention_settings", set())
        for key in allowed:
            if key not in att:
                continue
            val = att.get(key)
            try:
                if key == "max_items_per_group":
                    val = min(max(int(val), 3), 50)
                elif key in (
                    "enabled",
                    "show_missing_description",
                    "show_missing_tags",
                ):
                    if isinstance(val, bool):
                        pass
                    elif isinstance(val, str):
                        if val.lower() in ("true", "1", "yes", "on"):
                            val = True
                        elif val.lower() in ("false", "0", "no", "off", ""):
                            val = False
                        else:
                            continue
                    else:
                        val = bool(val)
            except Exception:
                continue
            updates[f"attention_settings.{key}"] = val

    return updates

