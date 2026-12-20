"""בדיקות יחידה למנגנון פתקים דביקים"""

import re
import sys
from pathlib import Path
import unittest
from unittest.mock import MagicMock
import base64
from bson import ObjectId
from flask import Flask

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import importlib
sticky_mod = importlib.import_module('webapp.sticky_notes_api')
from webapp.sticky_notes_api import _as_note_response, _resolve_scope, _decode_content_b64


class TestNoteResponse(unittest.TestCase):
    def test_as_note_response_returns_the_content_as_stored(self):
        """בלי פענוח: ``&quot;`` שבמסד חוזר כ-``&quot;``. עד אוקטובר 2026 חזר ``"``."""
        doc = {
            '_id': '1',
            'file_id': 'file',
            'content': '&quot;שלום&quot; &amp; ?a=1&copy=2',
            'position_x': 120,
            'position_y': 260,
            'width': 300,
            'height': 200,
            'color': '#ffffcc',
            'is_minimized': False,
            'created_at': None,
            'updated_at': None,
            'anchor_id': None,
            'anchor_text': None,
        }
        note = _as_note_response(doc)
        self.assertEqual(note['content'], '&quot;שלום&quot; &amp; ?a=1&copy=2')
        self.assertEqual(note['size']['width'], 300)
        self.assertEqual(note['size']['height'], 200)


class TestCreateFailureMessages(unittest.TestCase):
    """➕ ו"הוסיפו פתק ראשון" מציגים הודעה משלהן לשני קודים בלבד — ``note_quota_exceeded`` ו-``note_quota_unknown``
    (``_createFailureMessage`` ב-``sticky-notes.js``); כל קוד אחר הוא "הפתק לא נוצר". ההודעות כתובות ב-
    ``NOTE_CREATE_MESSAGES``, והקודים — בשלושת הנתיבים שיוצרים פתק. הבדיקה קוראת את שני הצדדים, כדי שקוד שישתנה בשרת,
    או בנתיב אחד מהשלושה בלבד, ייפול כאן ולא יהפוך בשקט ל"הפתק לא נוצר. נסו שוב." על תקרה מלאה."""

    QUOTA_CODES = {'note_quota_exceeded', 'note_quota_unknown'}

    def test_every_create_route_answers_the_quota_codes_and_the_client_has_a_message_for_each(self):
        import inspect

        js = (ROOT / 'webapp' / 'static' / 'js' / 'sticky-notes.js').read_text(encoding='utf-8')
        block = js.split('const NOTE_CREATE_MESSAGES = Object.freeze({', 1)[1].split('});', 1)[0]
        messages = set(re.findall(r"^\s{4}([a-z_]+): '", block, flags=re.M))
        mapper = js.split('_createFailureMessage(out, signal){', 1)[1].split('\n    }\n', 1)[0]
        mapped = set(re.findall(r"code === '([a-z_]+)'", mapper))
        self.assertEqual(mapped, self.QUOTA_CODES)
        self.assertTrue(self.QUOTA_CODES <= messages, sorted(self.QUOTA_CODES - messages))
        for route in (sticky_mod.create_note, sticky_mod.create_board_note, sticky_mod.create_repo_note):
            returned = set(re.findall(r"'error': '([a-z_]+)'", inspect.getsource(route)))
            self.assertTrue(self.QUOTA_CODES <= returned, (route.__name__, sorted(returned)))


class TestSavedNoteIdRule(unittest.TestCase):
    """כפתור המזהה מעתיק רק מזהה ש-``SAVED_NOTE_ID_RE`` שב-``sticky-notes.js`` מקבל.

    הכלל שם הוא עותק, בצד הלקוח, של שתי עובדות על השרת: מה ש-``_as_note_response``
    שולח (``str`` של ה-``_id``), ומה ש-``codekeeper_get_note`` מפענח (``ObjectId(str(note_id))``
    ב-``get_note`` של ``mcp_server/backend.py``). שני העותקים נכונים היום, ואין ביניהם שום
    קשר בקוד. הבדיקה קוראת את הכלל מקובץ ה-JS ומשווה אותו לשתי העובדות, כדי שסחיפה
    תיפול כאן — ולא תתגלה כ"הפתק עוד לא נשמר" על כל פתק, או כמזהה שהסוכן לא מצליח לקרוא.
    """

    @staticmethod
    def _client_rule():
        js = (ROOT / 'webapp' / 'static' / 'js' / 'sticky-notes.js').read_text(encoding='utf-8')
        m = re.search(r"const SAVED_NOTE_ID_RE = /\^(.+)\$/([a-z]*);", js)
        assert m, 'SAVED_NOTE_ID_RE לא נמצא, או שאינו מעוגן בשני הקצוות — צריך לעדכן את התרגום כאן'
        assert set(m.group(2)) <= {'i'}, f'דגל שהבדיקה אינה יודעת לתרגם לפייתון: {m.group(2)!r}'
        # ``\Z`` ולא ``$``: בפייתון ``$`` מתאים גם לפני ``\n`` שבסוף, וב-JS (בלי ``m``) לא.
        # ``re.ASCII``: ב-JS ``\d`` הוא רק 0-9, ובפייתון בלי הדגל הוא גם ספרות בכתבים אחרים.
        return re.compile(r'\A' + m.group(1) + r'\Z', re.ASCII | (re.IGNORECASE if 'i' in m.group(2) else 0))

    def test_every_id_the_server_sends_is_copied(self):
        rule = self._client_rule()
        for target in ({'file_id': 'f'}, {'board_id': 'b'}, {'repo_name': 'r', 'repo_path': 'a.py'}):
            for _ in range(50):
                sent = _as_note_response({'_id': ObjectId(), **target})['id']
                self.assertTrue(rule.search(sent), f'הלקוח היה עונה "הפתק עוד לא נשמר" על {sent!r}')

    def test_every_id_the_client_copies_is_read_by_get_note_as_the_same_note(self):
        """מה שהכלל מקבל — ``ObjectId`` מקבל, ומפענח לאותו מזהה.

        ההשוואה היא על הסבב המלא ולא רק על "לא נזרקה חריגה": ``bytes.fromhex`` מדלג על
        רווחים בין זוגות ספרות, ולכן מחרוזת של 24 תווים עם שני רווחים בתוכה עוברת את
        ``ObjectId`` — ומפוענחת למזהה אחר, של 22 ספרות.
        """
        rule = self._client_rule()
        hexid = str(ObjectId())
        candidates = [
            hexid, hexid.upper(), hexid[:12].upper() + hexid[12:],
            hexid[:-1], hexid + '0', ' ' + hexid[1:], hexid[:-1] + ' ', hexid + '\n',
            hexid[:10] + '  ' + hexid[10:22], hexid[:-1] + 'g', '٣' + hexid[1:],
        ]
        accepted = [c for c in candidates if rule.search(c)]
        self.assertIn(hexid.upper(), accepted, 'בקרה: הכלל מקבל אותיות גדולות, כמו ש-ObjectId מקבל')
        for copied in accepted:
            self.assertEqual(str(ObjectId(copied)), copied.lower(), f'{copied!r} מפוענח למזהה אחר')


class TestStickyScope(unittest.TestCase):
    def test_resolve_scope_collects_related_versions(self):
        db = MagicMock()
        db.code_snippets = MagicMock()
        db.code_snippets.find_one.return_value = {'file_name': 'Notes.md'}
        db.code_snippets.find.return_value = [
            {'_id': '64a000000000000000000001'},
            {'_id': '64a000000000000000000002'},
        ]
        scope_id, file_name, related_ids = _resolve_scope(db, 42, '64a000000000000000000003')
        self.assertEqual(file_name, 'Notes.md')
        self.assertTrue(scope_id.startswith('user:42:file:'))
        self.assertIn('64a000000000000000000003', related_ids)
        self.assertIn('64a000000000000000000001', related_ids)
        self.assertEqual(len(related_ids), len(set(related_ids)))

    def test_resolve_scope_without_match_returns_only_input(self):
        db = MagicMock()
        db.code_snippets = MagicMock()
        db.code_snippets.find_one.return_value = None
        db.code_snippets.find.return_value = []
        scope_id, file_name, related_ids = _resolve_scope(db, 7, 'plain-id')
        self.assertIsNone(scope_id)
        self.assertIsNone(file_name)
        self.assertEqual(related_ids, ['plain-id'])


class TestStickyNotesContentB64(unittest.TestCase):
    def test_decode_content_b64_simple_ascii(self):
        b64 = base64.b64encode(b"curl -s https://example.com").decode("ascii")
        self.assertEqual(_decode_content_b64(b64), "curl -s https://example.com")

    def test_decode_content_b64_utf8_and_urlsafe_no_padding(self):
        txt = "שלום 🌍 curl"
        b64 = base64.urlsafe_b64encode(txt.encode("utf-8")).decode("ascii").rstrip("=")
        self.assertEqual(_decode_content_b64(b64), txt)

    def test_decode_content_b64_invalid_raises(self):
        with self.assertRaises(ValueError):
            _decode_content_b64("!!!not-base64!!!")

    def test_decode_content_b64_non_string_raises(self):
        with self.assertRaises(ValueError):
            _decode_content_b64(123)  # type: ignore[arg-type]


class _StubColl:
    def __init__(self):
        self._docs = []
        self.calls = []

    def create_index(self, *args, **kwargs):
        return None

    def create_indexes(self, *args, **kwargs):
        return None

    def count_documents(self, query, *args, **kwargs):
        # נוסף כשהתקרה למשתמש התחילה להיאכף. בלי זה ``_count_or_none``
        # מחזיר ``None``, וההתנהגות ה-fail-closed חוסמת כל יצירה —
        # כלומר ה-stub, ולא הקוד, היה מקור הכשל.
        return sum(
            1 for d in self._docs
            if all(d.get(k) == v for k, v in query.items())
        )

    def insert_one(self, doc):
        self._docs.append(dict(doc))
        class R:
            inserted_id = doc.get("_id") or "1"
        return R()

    def find_one(self, query, *args, **kwargs):
        for d in self._docs:
            ok = True
            for k, v in query.items():
                if d.get(k) != v:
                    ok = False
                    break
            if ok:
                return d
        return None

    def update_one(self, filt, update, upsert=False):
        self.calls.append(("update_one", filt, update, upsert))
        target = self.find_one(filt)
        if target and isinstance(update, dict) and "$set" in update:
            target.update(update["$set"])
        class R:
            matched_count = 1 if target else 0
            modified_count = 1 if target else 0
        return R()


class _StubDB:
    def __init__(self):
        self.sticky_notes = _StubColl()
        self.note_reminders = _StubColl()
        self.code_snippets = MagicMock()
        self.code_snippets.find_one.return_value = None
        self.code_snippets.find.return_value = []


def _make_app(db_stub):
    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.register_blueprint(sticky_mod.sticky_notes_bp)
    return app


class TestStickyNotesApiContentB64(unittest.TestCase):
    def setUp(self):
        self.db = _StubDB()
        self.user_id = 42
        self.file_id = "64a000000000000000000003"
        self.note_id = "507f1f77bcf86cd799439011"
        # Patch module globals but restore in tearDown to avoid leaking across suite
        self._orig_get_db = sticky_mod.get_db
        self._orig_ensure_indexes = getattr(sticky_mod, "_ensure_indexes", None)
        sticky_mod.get_db = lambda: self.db
        sticky_mod._ensure_indexes = lambda: None
        self.app = _make_app(self.db)
        self.client = self.app.test_client()

    def tearDown(self):
        try:
            sticky_mod.get_db = self._orig_get_db
        except Exception:
            pass
        try:
            if self._orig_ensure_indexes is not None:
                sticky_mod._ensure_indexes = self._orig_ensure_indexes
        except Exception:
            pass

    def _login(self):
        with self.client.session_transaction() as sess:
            sess["user_id"] = self.user_id
            sess["user_data"] = {"first_name": "Test"}

    def test_create_note_accepts_content_b64_and_stores_plain_text(self):
        self._login()
        content = "curl שלום"
        content_b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
        r = self.client.post(
            f"/api/sticky-notes/{self.file_id}",
            json={"content_b64": content_b64, "position": {"x": 1, "y": 2}, "size": {"width": 260, "height": 200}},
        )
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.get_json()["ok"])
        self.assertTrue(self.db.sticky_notes._docs)
        self.assertEqual(self.db.sticky_notes._docs[-1]["content"], content)

    def test_update_note_accepts_content_b64(self):
        self._login()
        oid = sticky_mod.ObjectId(self.note_id)
        self.db.sticky_notes._docs.append({"_id": oid, "user_id": self.user_id, "file_id": self.file_id, "updated_at": None})
        content = "curl update ✓"
        content_b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
        r = self.client.put(f"/api/sticky-notes/note/{self.note_id}", json={"content_b64": content_b64})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])
        self.assertEqual(self.db.sticky_notes._docs[-1]["content"], content)


    #: מה שהדפדפן שולח כשמשתמש מקליד את הטקסט הזה בפתק: ישויות בטקסט, בקוד בשורה
    #: ובבלוק קוד, URL עם שם legacy בלי נקודה-פסיק, CRLF, תו בקרה, ורווחים בקצוות.
    TYPED = (
        "&amp; &lt;div&gt; &quot;\n"
        "`&amp; &lt;div&gt; &quot;`\n"
        "```\n&amp; &lt;div&gt; &quot;\n```\n"
        "https://x.test/?a=1&copy=2&params=3\r\n"
        "bell\x07  \n"
    )

    @staticmethod
    def _b64(text):
        return base64.b64encode(text.encode("utf-8")).decode("ascii")

    def test_create_stores_the_content_exactly_as_typed(self):
        """עד אוקטובר 2026 נשמר כאן ``& <div> "`` — כבר בשמירה הראשונה."""
        self._login()
        r = self.client.post(f"/api/sticky-notes/{self.file_id}", json={"content_b64": self._b64(self.TYPED)})
        self.assertEqual(r.status_code, 201, r.get_json())
        self.assertEqual(self.db.sticky_notes._docs[-1]["content"], self.TYPED)

    def test_update_stores_the_content_exactly_as_typed(self):
        self._login()
        oid = sticky_mod.ObjectId(self.note_id)
        self.db.sticky_notes._docs.append({"_id": oid, "user_id": self.user_id, "file_id": self.file_id, "updated_at": None})
        r = self.client.put(f"/api/sticky-notes/note/{self.note_id}", json={"content_b64": self._b64(self.TYPED)})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.db.sticky_notes._docs[-1]["content"], self.TYPED)

    def test_content_that_is_not_a_string_is_refused(self):
        """U3: עד אוקטובר 2026 ``str()`` שמר מילון כ-``"{'a': 1}"``. היום — 400, ושום דבר לא נכתב."""
        self._login()
        for bad in ({"a": 1}, ["x"], 5):
            r = self.client.post(f"/api/sticky-notes/{self.file_id}", json={"content": bad})
            self.assertEqual(r.status_code, 400, bad)
            self.assertEqual(r.get_json(), {"ok": False, "error": "invalid_content"})
        self.assertEqual(self.db.sticky_notes._docs, [])

    def test_content_over_the_ceiling_is_refused_not_clipped(self):
        self._login()
        long_text = "א" * (sticky_mod.MAX_NOTE_CHARS + 1)
        r = self.client.post(f"/api/sticky-notes/{self.file_id}", json={"content_b64": self._b64(long_text)})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json(), {"ok": False, "error": "content_too_long", "max": sticky_mod.MAX_NOTE_CHARS})
        self.assertEqual(self.db.sticky_notes._docs, [])

class TestSyncStickyNotesOnRename(unittest.TestCase):
    """בדיקות ל-sync_sticky_notes_on_rename מ-sticky_notes_scope."""

    def setUp(self):
        from sticky_notes_scope import make_scope_id, sync_sticky_notes_on_rename
        self.make_scope_id = make_scope_id
        self.sync = sync_sticky_notes_on_rename

        self.user_id = 12345
        self.old_name = "notes.md"
        self.new_name = "my_notes.md"
        self.old_scope = make_scope_id(self.user_id, self.old_name)
        self.new_scope = make_scope_id(self.user_id, self.new_name)

        # Mock DB
        self.db = MagicMock()
        self.db.sticky_notes = MagicMock()
        self.db.code_snippets = MagicMock()
        self.db.code_snippets.find.return_value = [{"_id": "abc123"}, {"_id": "def456"}]

    def test_updates_scope_and_file_name(self):
        self.sync(self.db, self.user_id, self.old_name, self.new_name)
        self.db.sticky_notes.update_many.assert_called_once()
        call_args = self.db.sticky_notes.update_many.call_args
        query = call_args[0][0]
        update = call_args[0][1]
        self.assertEqual(query["user_id"], self.user_id)
        self.assertIn("$or", query)
        self.assertEqual(update["$set"]["scope_id"], self.new_scope)
        self.assertEqual(update["$set"]["file_name"], self.new_name)
        # שינוי שם של הקובץ אינו עריכה של הפתק (``sticky_notes_target.NOTE_EDIT_FIELDS``)
        self.assertNotIn("updated_at", update["$set"])

    def test_sets_new_file_id_when_provided(self):
        self.sync(self.db, self.user_id, self.old_name, self.new_name, new_file_id="new_id_999")
        call_args = self.db.sticky_notes.update_many.call_args
        update = call_args[0][1]
        self.assertEqual(update["$set"]["file_id"], "new_id_999")

    def test_does_not_set_file_id_when_empty(self):
        self.sync(self.db, self.user_id, self.old_name, self.new_name)
        call_args = self.db.sticky_notes.update_many.call_args
        update = call_args[0][1]
        self.assertNotIn("file_id", update["$set"])

    def test_noop_when_names_equal(self):
        self.sync(self.db, self.user_id, "same.md", "same.md")
        self.db.sticky_notes.update_many.assert_not_called()

    def test_noop_when_old_name_empty(self):
        self.sync(self.db, self.user_id, "", self.new_name)
        self.db.sticky_notes.update_many.assert_not_called()

    def test_noop_when_no_sticky_notes_collection(self):
        self.db.sticky_notes = None
        # Should not raise
        self.sync(self.db, self.user_id, self.old_name, self.new_name)

    def test_includes_old_file_ids_in_query(self):
        self.sync(self.db, self.user_id, self.old_name, self.new_name)
        call_args = self.db.sticky_notes.update_many.call_args
        query = call_args[0][0]
        or_clauses = query["$or"]
        file_id_clause = [c for c in or_clauses if "file_id" in c]
        self.assertTrue(file_id_clause)
        self.assertIn("abc123", file_id_clause[0]["file_id"]["$in"])
        self.assertIn("def456", file_id_clause[0]["file_id"]["$in"])

    def test_uses_provided_old_file_ids(self):
        self.sync(self.db, self.user_id, self.old_name, self.new_name, old_file_ids=["custom_id"])
        # Should NOT query code_snippets when old_file_ids provided
        self.db.code_snippets.find.assert_not_called()
        call_args = self.db.sticky_notes.update_many.call_args
        query = call_args[0][0]
        or_clauses = query["$or"]
        file_id_clause = [c for c in or_clauses if "file_id" in c]
        self.assertTrue(file_id_clause)
        self.assertIn("custom_id", file_id_clause[0]["file_id"]["$in"])

    def test_works_when_code_snippets_returns_empty(self):
        """כשה-DB לא מחזיר file_ids (למשל אחרי rename), הסנכרון עדיין עובד דרך scope_id."""
        self.db.code_snippets.find.return_value = []
        self.sync(self.db, self.user_id, self.old_name, self.new_name)
        call_args = self.db.sticky_notes.update_many.call_args
        query = call_args[0][0]
        or_clauses = query["$or"]
        # scope_id clause should always be present
        scope_clause = [c for c in or_clauses if "scope_id" in c]
        self.assertTrue(scope_clause)
        self.assertEqual(scope_clause[0]["scope_id"], self.old_scope)
        # file_id clause should NOT be present when no ids found
        file_id_clause = [c for c in or_clauses if "file_id" in c]
        self.assertFalse(file_id_clause)


if __name__ == "__main__":
    unittest.main()


class TestNoteColorResponse(unittest.TestCase):
    """חוזה הצבע בתשובת ה-API — שני שדות, וערך אחד במסד.

    ``color`` נשאר **תמיד ``hex`` חוקי** כי הצרכן היחיד שלו הוא
    ``style.backgroundColor``; ``color_id`` הוא מה שבאמת מאוחסן, והוא מה
    שהבורר מסמן ומה שסינון לפי צבע ישווה אליו. הפיצול הזה הוא מה שמאפשר
    ללקוח שנטען מקאש ישן להמשיך לצבוע נכון אחרי שהמסד עבר למזהים.
    """

    @staticmethod
    def _doc(color):
        return {
            '_id': '1', 'file_id': 'f', 'content': 'x',
            'position_x': 1, 'position_y': 1, 'width': 200, 'height': 150,
            'color': color, 'is_minimized': False,
            'created_at': None, 'updated_at': None,
            'anchor_id': None, 'anchor_text': None,
        }

    def test_a_stored_palette_id_is_returned_as_both_hex_and_id(self):
        note = _as_note_response(self._doc('pink_light'))
        self.assertEqual(note['color'], '#ffdbdf')
        self.assertEqual(note['color_id'], 'pink_light')

    def test_an_existing_note_is_in_the_palette_without_changing_shade(self):
        """פתק של משתמש קיים, בלי שהמיגרציה רצה עליו.

        הוא מסומן נכון בבורר ו**נראה בדיוק כפי שנראה תמיד** — הצהוב
        הקיים הוא צבע בפלטה בזכות עצמו. זו גם הסיבה שהסקריפט אינו תנאי
        לפריסה אלא רק ליישור צורות הכתיבה במסד.
        """
        note = _as_note_response(self._doc('#FFFFCC'))
        self.assertEqual(note['color_id'], 'yellow')
        self.assertEqual(note['color'], '#ffffcc', 'הגוון לא זז')

    def test_a_legacy_colour_keeps_its_own_hex_and_reports_no_id(self):
        note = _as_note_response(self._doc('#AABBCC'))
        self.assertEqual(note['color'], '#aabbcc', 'ממשיך להיראות אותו דבר')
        self.assertEqual(note['color_id'], '', 'אינו בפלטה — וזו התשובה הנכונה')

    def test_a_missing_or_broken_colour_never_returns_an_invalid_css_value(self):
        """מחרוזת ריקה ב-``backgroundColor`` משאירה פתק שקוף על גבי הקוד.

        לכן הנפילה כאן היא לגוון ברירת המחדל ולא ל-``''`` — גם למסמך בלי
        שדה ``color`` כלל, וגם לערך שאינו מחרוזת.
        """
        for broken in (None, '', 'שטויות', 5, ['#ffffcc'], {'hex': '#ffffcc'}):
            with self.subTest(broken=broken):
                note = _as_note_response(self._doc(broken))
                self.assertEqual(note['color'], '#ffffcc')

        doc = self._doc('x')
        doc.pop('color')
        self.assertEqual(_as_note_response(doc)['color'], '#ffffcc')
