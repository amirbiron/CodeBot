"""התראת push על תגובת סוכן בשרשור — שולח האירועים של הוובאפ, מול מונגו אמיתי.

האירוע נכתב ל-``push_events`` **בדיוק כמו שה-MCP כותב אותו** (``nt.note_comment_push_event``), והשולח
האמיתי (``_send_due_events_once``) שולף, בונה ומסמן — מול המסד. רק המסירה עצמה (``pywebpush``)
מוחלפת בלוכדת. כך הטסט עובר דרך ההיטלה הקבועה של השולח: שדה שחסר בה מגיע לבונה כ-``None``, הבונה
מחזיר ``None``, והאירוע נסגר בלי שנשלח — ולכן ``test_an_agent_comment_is_sent_with_what_the_click_needs``
נופל כשמסירים מההיטלה את שדות האירוע.

הדילוג הוא ב-fixture ולא ב-``pytestmark`` (``bugbot-rules/import-time-side-effects.md`` §3), ורק על
"אין שרת" (``mongo_reachable``).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("pymongo")
pytest.importorskip("flask")

from bson import ObjectId  # noqa: E402
from pymongo.errors import PyMongoError  # noqa: E402

from _note_threads_harness import insert_board, insert_note, mongo_reachable, temp_database  # noqa: E402

import note_threads as nt  # noqa: E402

USER = 7
#: סימני הכיוון ש-``push_api._notification_text`` מוסיף לכותרת ולגוף (``tests/test_push_text_direction.py``).
#: כתובים כרצף escape ולא כתו עצמו: bandit ו-ruff מסמנים תו כיווניות בקוד המקור כ-Trojan Source.
RLM, RLI, FSI, PDI = "\u200f", "\u2067", "\u2068", "\u2069"
T0 = datetime(2026, 10, 1, 9, 0, tzinfo=timezone.utc)
LONG_BODY = (
    "מצאתי את המקור: גוף הפתק מקבל dir=\"rtl\" ברמת הקונטיינר, והירושה עוברת גם לבלוקי קוד. "
    "הוספתי dir=\"ltr\" ל-pre ול-code, ושמרתי יישור לימין לטקסט הרגיל. נשאר מקרה אחד."
)


@pytest.fixture(scope="module")
def _mongo():
    if not mongo_reachable():
        pytest.skip("דורש MONGODB_URL עם שרת מונגו נגיש")


@pytest.fixture
def db(_mongo):
    with temp_database("codebot_threads_push_it_") as database:
        yield database


class _Sender:
    """השולח האמיתי מעל המסד הזמני, עם מסירה שנלכדת במקום ``pywebpush``."""

    def __init__(self, monkeypatch: Any, db: Any) -> None:
        import webapp.push_api as push_api

        self.module = push_api
        self.db = db
        self.delivery_db = db
        self.sent: list[dict] = []
        monkeypatch.setattr(push_api, "get_db", lambda: db)
        monkeypatch.setattr(
            push_api, "_open_delivery",
            lambda uid: SimpleNamespace(db=self.delivery_db, subs=[{"endpoint": "https://push.test/e"}],
                                        endpoints_to_delete=set(), user_id=uid),
        )

        def _deliver(ctx: Any, payload: dict, *, idempotency_key: str = "") -> bool:
            self.sent.append(payload)
            return True

        monkeypatch.setattr(push_api, "_deliver_payload", _deliver)

    def run(self) -> list[dict]:
        self.module._send_due_events_once()
        return self.sent

    def events(self) -> list[dict]:
        return list(self.db.push_events.find({}).sort("_id", 1))


@pytest.fixture
def sender(monkeypatch, db):
    return _Sender(monkeypatch, db)


def _agent(client: Any = "claude-code") -> dict:
    return nt.agent_author(client=client, working_on="תיקון כיוון קוד")


def _comment_event(db: Any, *, title: str | None = "כיוון טקסט בבלוקי קוד", body: str = LONG_BODY,
                   author: Any = None, minutes: int = 0, blocks_on_user: bool = False) -> tuple[str, str, str]:
    """פתק, שרשור עם תגובת סוכן, ואירוע ההתראה עליה — בדיוק כמו שה-MCP רושם אותו. ``blocks_on_user`` — התגובה
    מסומנת "עצר ומחכה לך"."""
    board = insert_board(db, USER)
    note = insert_note(db, USER, board_id=board, title=title)
    author = author or _agent()
    res = nt.create_thread(db[nt.NOTE_THREADS_COLLECTION], user_id=USER, note_id=note, author=author,
                           body=body, blocks_on_user=blocks_on_user, now=T0 + timedelta(minutes=minutes))
    assert res["ok"], res
    event_author = author if author["kind"] == nt.AUTHOR_AGENT else _agent()
    event = nt.note_comment_push_event(
        user_id=USER, note_id=note, thread_id=res["thread_id"], comment_id=res["comment_id"],
        author=event_author, target_ref={"target": "board", "board_id": board},
        now=T0 + timedelta(minutes=minutes),
    )
    db.push_events.insert_one(event)
    return note, res["thread_id"], res["comment_id"]


def test_an_agent_comment_is_sent_with_what_the_click_needs(sender, db):
    note, thread_id, _comment_id = _comment_event(db)
    sent = sender.run()
    assert len(sent) == 1, sent
    payload = sent[0]
    title = f'{RLM}💬 {FSI}CC{PDI} הגיב על "{RLI}כיוון טקסט בבלוקי קוד{PDI}"'
    body = payload["notification"]["body"]
    assert payload["notification"]["title"] == title
    assert body.startswith(RLM + RLI + "מצאתי את המקור") and body.endswith("…" + PDI), body
    assert len(body) == sender.module._PUSH_COMMENT_PREVIEW_MAX_CHARS + 1 + len(RLM + RLI + PDI), \
        "קיצור בתווים, עם … אחד — וסימני הכיוון נוספים אחריו ואינם נספרים בתקרה"
    assert payload["notification"]["actions"] == [], "בלי כפתורי תזכורת על תגובה"
    assert payload["notification"]["tag"] == f"note-thread-{thread_id}"
    assert payload["data"] == {
        "type": "note_comment", "note_id": note, "thread_id": thread_id,
        "file_id": "", "board_id": "", "title": title, "body": body,
    }
    [event] = sender.events()
    assert event["needs_push"] is False and event.get("sent_at") is not None, event


def test_a_note_without_a_title_is_named_generically(sender, db):
    _comment_event(db, title=None, body="קצר")
    [payload] = sender.run()
    assert payload["notification"]["title"] == f"{RLM}💬 {FSI}CC{PDI} הגיב על פתק"
    assert payload["notification"]["body"] == f"{RLM}{RLI}קצר{PDI}"


def test_a_marked_comment_says_it_stopped_and_is_waiting_in_the_title(sender, db):
    """תגובה מסומנת "עצר ומחכה לך": "עצר ומחכה לך" בא במקום "הגיב על" — כבר מההתראה רואים שהעבודה נעצרה. בפתק עם שם
    ובפתק בלי שם. הסימון נקרא מהתגובה הטרייה, בזמן השליחה; גוף ההתראה ושאר המטען — כמו בכל תגובה."""
    note, thread_id, _ = _comment_event(db, blocks_on_user=True, body="קצר")
    _comment_event(db, title=None, blocks_on_user=True, body="קצר", minutes=1)
    first, second = sender.run()
    assert first["notification"]["title"] == f'{RLM}💬 {FSI}CC{PDI} עצר ומחכה לך ב"{RLI}כיוון טקסט בבלוקי קוד{PDI}"'
    assert second["notification"]["title"] == f"{RLM}💬 {FSI}CC{PDI} עצר ומחכה לך בפתק"
    assert first["notification"]["body"] == f"{RLM}{RLI}קצר{PDI}"
    assert first["data"]["note_id"] == note and first["data"]["thread_id"] == thread_id
    assert first["data"]["title"] == first["notification"]["title"]


@pytest.mark.parametrize("client, label", [("Gemini", "Gemini"), ("Anthropic/ClaudeAI", "Claude"),
                                           ("Cursor", "Cursor"), (None, nt.UNKNOWN_AGENT_LABEL)])
def test_the_author_label_comes_from_the_module(sender, db, client, label):
    _comment_event(db, body="x", author=_agent(client))
    [payload] = sender.run()
    opener = RLI if label == nt.UNKNOWN_AGENT_LABEL else FSI
    assert payload["notification"]["title"].startswith(f"{RLM}💬 {opener}{label}{PDI} הגיב")


def test_a_secret_in_the_comment_is_redacted_before_it_is_cut(sender, db):
    """K13: גוף ההתראה מוצג במסך הנעילה, וה-SW מדווח את תחילתו לשרת. הניקוי קודם לקיצור — טוקן
    שהיה נחתך קודם היה קצר מהדפוס, ומחציתו הייתה עוברת."""
    token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0" * 2
    _comment_event(db, body=("א" * 100) + " " + token)
    [payload] = sender.run()
    assert "ghp_" not in payload["notification"]["body"]
    assert "ghp_" not in payload["data"]["body"]
    assert "REDACTED" in payload["notification"]["body"]


def test_a_secret_in_an_unknown_client_name_is_redacted_from_the_title(sender, db):
    """K13: לקוח שאינו מוכר מוצג בשם שהוא עצמו מסר בחיבור (``nt.author_label``), והשם הזה
    נכנס לכותרת שבמסך הנעילה — ולכן הוא עובר את אותו ניקוי כמו שם הפתק והתגובה."""
    token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0" * 2
    _comment_event(db, body="x", author=_agent(f"agent {token}"))
    [payload] = sender.run()
    for title in (payload["notification"]["title"], payload["data"]["title"]):
        assert "ghp_" not in title
        assert "REDACTED" in title


@pytest.mark.parametrize("what", ["note_deleted", "thread_deleted", "not_an_agent", "other_note"])
def test_nothing_to_open_is_closed_without_sending(sender, db, what):
    note, thread_id, _ = _comment_event(db, author=nt.user_author() if what == "not_an_agent" else None)
    if what == "note_deleted":
        db.sticky_notes.delete_one({"_id": ObjectId(note)})
    elif what == "thread_deleted":
        db[nt.NOTE_THREADS_COLLECTION].delete_one({"_id": ObjectId(thread_id)})
    elif what == "other_note":
        # האירוע מצביע על שרשור של פתק אחר של אותו משתמש.
        db.push_events.update_one({}, {"$set": {"note_id": insert_note(db, USER, board_id=insert_board(db, USER))}})
    assert sender.run() == []
    [event] = sender.events()
    assert (event["needs_push"], event.get("skipped_reason")) == (False, "incomplete_event"), event


@pytest.mark.parametrize("left_behind", [True, False])
def test_a_comment_deleted_before_sending_is_closed_without_sending(sender, db, left_behind):
    """תגובת סוכן שהמשתמש מחק אחרי שהאירוע נרשם ולפני שנשלח: אין התראה. כשהיא הייתה היחידה בשרשור
    במקומה עומדת "התגובה נמחקה" **עם אותו מזהה** (``nt.delete_comment``), ולכן השולח מוצא אותה לפי המזהה —
    ובלי גוף וכותב היא נסגרת כ-``incomplete_event``, ולא נשלחת התראה עם גוף ריק. כשבשרשור יש עוד תגובה,
    התגובה יורדת לגמרי ואינה נמצאת."""
    note, thread_id, comment_id = _comment_event(db)
    coll = db[nt.NOTE_THREADS_COLLECTION]
    if not left_behind:
        assert nt.add_comment(coll, user_id=USER, note_id=note, thread_id=thread_id,
                              author=nt.user_author(), body="תודה")["ok"]
    res = nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=thread_id, comment_id=comment_id)
    assert res["ok"] and res["removed"] is (not left_behind), res

    assert sender.run() == []
    [event] = sender.events()
    assert (event["needs_push"], event.get("skipped_reason")) == (False, "incomplete_event"), event


def test_a_placeholder_is_never_notified_even_with_an_author_and_a_body():
    """**ההגנה המפורשת נבדקת לבדה.** היום "התגובה נמחקה" ממילא בלי כותב ובלי גוף, ולכן גם הבדיקות שאחריה
    בבונה היו מסננות אותה (הבדיקה שמעל עוברת גם בלי ``nt.is_deleted_comment``). כאן היא נבנית עם שניהם —
    כך שינוי עתידי בצורה שלה לא יפתח התראה עם גוף ריק או ישן. בלי מסד: הבונה מקבל את מה שנקרא כמילונים."""
    import webapp.push_api as push_api

    note, thread, comment = "a" * 24, "b" * 24, "c" * 24
    event = {"note_id": note, "thread_id": thread, "comment_id": comment}
    alive = {"note_id": note, "author": _agent(), "body": "גוף"}
    build = lambda c: push_api._build_note_comment_payload(  # noqa: E731
        event, note_titles={note: "פתק"}, comments={(thread, comment): c})

    assert build(alive) is not None, "בקרה: תגובה חיה באותה צורה כן מתריעה"
    assert build({**alive, "deleted_at": T0}) is None


def test_one_batch_reads_notes_and_comments_once_not_per_event(sender, db):
    """R8: שלושה אירועים במנה — שאילתה אחת לשמות הפתקים ואחת לתגובות, ולא קריאה לכל אירוע."""
    for minutes in range(3):
        _comment_event(db, body=f"תגובה {minutes}", minutes=minutes)
    calls = {"notes_find": 0, "threads_aggregate": 0}

    class _Counting:
        def __init__(self, coll: Any, method: str, key: str) -> None:
            self._coll, self._method, self._key = coll, method, key

        def __getattr__(self, name: str) -> Any:
            attr = getattr(self._coll, name)
            if name != self._method:
                return attr

            def _counted(*args: Any, **kwargs: Any) -> Any:
                calls[self._key] += 1
                return attr(*args, **kwargs)

            return _counted

    class _CountingDb:
        def __init__(self, real: Any) -> None:
            self._real = real
            self.sticky_notes = _Counting(real.sticky_notes, "find", "notes_find")

        def __getitem__(self, name: str) -> Any:
            coll = self._real[name]
            return _Counting(coll, "aggregate", "threads_aggregate") if name == nt.NOTE_THREADS_COLLECTION else coll

        def __getattr__(self, name: str) -> Any:
            return getattr(self._real, name)

    sender.delivery_db = _CountingDb(db)
    assert len(sender.run()) == 3
    assert calls == {"notes_find": 1, "threads_aggregate": 1}, calls


def test_a_database_failure_while_preparing_leaves_the_events_pending(sender, db):
    """כשל קריאה חולף אינו סיבה לסגור אירוע — הסגירה היא מצב סופי. הם נשארים לסבב הבא."""
    _comment_event(db)

    class _Broken:
        def find(self, *args: Any, **kwargs: Any):
            raise PyMongoError("simulated")

    class _BrokenDb:
        def __init__(self, real: Any) -> None:
            self._real = real
            self.sticky_notes = _Broken()

        def __getitem__(self, name: str) -> Any:
            return self._real[name]

        def __getattr__(self, name: str) -> Any:
            return getattr(self._real, name)

    sender.delivery_db = _BrokenDb(db)
    assert sender.run() == []
    [event] = sender.events()
    assert event["needs_push"] is True and "skipped_reason" not in event, event


def test_the_projection_is_derived_from_what_the_builders_read():
    """ההיטלה נגזרת מההצהרות של הסוגים, כך שסוג חדש אינו יכול לשכוח את שדותיו."""
    import webapp.push_api as push_api

    projection = push_api._event_projection()
    for kind, spec in push_api._EVENT_KINDS.items():
        assert set(spec.fields) <= set(projection), kind
    assert {"note_id", "thread_id", "comment_id"} <= set(projection)
    assert {"_id", "user_id", "kind", "created_at", "attempts"} <= set(projection)


def test_a_file_saved_event_is_still_sent(sender, db):
    """רגרסיה: ``file_saved`` עובר עכשיו דרך הבורר החדש, באותה תוצאה."""
    db.push_events.insert_one({
        "user_id": USER, "kind": "file_saved", "file_name": "notes.md", "file_id": "f1", "created": True,
        "created_at": T0, "needs_push": True,
    })
    [payload] = sender.run()
    assert payload["notification"]["title"] == RLM + "📄 קובץ חדש נשמר"
    assert payload["data"]["type"] == "mcp_file_saved"
    assert payload["data"]["file_id"] == "f1"


def test_an_unknown_kind_is_still_closed_without_sending(sender, db):
    db.push_events.insert_one({"user_id": USER, "kind": "future_kind", "created_at": T0, "needs_push": True})
    assert sender.run() == []
    [event] = sender.events()
    assert (event["needs_push"], event.get("skipped_reason")) == (False, "unknown_kind")
