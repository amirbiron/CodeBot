"""עוגן של פתק קובץ בעדכון (PUT ו-batch) — ערך שאינו מחרוזת אינו מוחק את העוגן השמור.

עד דצמבר 2026 ``(value or '').strip()`` הפיל ערך כזה ב-500. כשהכלל עבר ל-``normalize_note_anchor`` הוא התחיל
להחזיר ``None`` לערך כזה — כלומר ``$set`` ל-``None``, שמוחק את העוגן ומנתק את הפתק מהשורה שלו, בשקט. עכשיו
``_apply_anchor_updates`` משמיט אותו (כמו צבע פסול), ו-``null`` ומחרוזת ריקה ממשיכים לנקות.
"""

from __future__ import annotations

import pytest

flask = pytest.importorskip("flask")

from _notes_mongo_fake import USER, make_client  # noqa: E402

NOTE_ID = "a" * 24


def _client(monkeypatch):
    client = make_client(monkeypatch, flask)
    client.db.sticky_notes.docs.append({
        "_id": NOTE_ID, "user_id": USER, "file_id": "f" * 24, "content": "גוף",
        "anchor_id": "h-intro", "anchor_text": "מבוא",
    })
    return client


def _stored(client):
    doc = client.db.sticky_notes.docs[0]
    return doc.get("anchor_id"), doc.get("anchor_text")


@pytest.mark.parametrize("bad", [123, {"x": 1}, ["h-other"], True])
def test_put_keeps_the_stored_anchor_when_the_value_is_not_text(monkeypatch, bad):
    client = _client(monkeypatch)
    resp = client.put(f"/api/sticky-notes/note/{NOTE_ID}", json={"anchor_id": bad, "anchor_text": bad, "content": "חדש"})

    assert resp.status_code == 200, resp.get_json()
    assert _stored(client) == ("h-intro", "מבוא")
    assert client.db.sticky_notes.docs[0]["content"] == "חדש"


@pytest.mark.parametrize("cleared", [None, "", "   "])
def test_put_clears_the_anchor_with_null_or_an_empty_string(monkeypatch, cleared):
    client = _client(monkeypatch)
    resp = client.put(f"/api/sticky-notes/note/{NOTE_ID}", json={"anchor_id": cleared, "anchor_text": cleared})

    assert resp.status_code == 200, resp.get_json()
    assert _stored(client) == (None, None)


def test_put_sets_a_text_anchor(monkeypatch):
    client = _client(monkeypatch)
    resp = client.put(f"/api/sticky-notes/note/{NOTE_ID}", json={"anchor_id": "  h-next ", "anchor_text": "הבא"})

    assert resp.status_code == 200, resp.get_json()
    assert _stored(client) == ("h-next", "הבא")


def test_batch_keeps_the_stored_anchor_when_the_value_is_not_text(monkeypatch):
    client = _client(monkeypatch)
    resp = client.post("/api/sticky-notes/batch", json={"updates": [
        {"id": NOTE_ID, "anchor_id": 5, "anchor_text": {"x": 1}, "content": "חדש"},
    ]})

    assert resp.status_code == 200, resp.get_json()
    assert _stored(client) == ("h-intro", "מבוא")
    assert client.db.sticky_notes.docs[0]["content"] == "חדש"


def test_batch_clears_the_anchor_with_null(monkeypatch):
    client = _client(monkeypatch)
    resp = client.post("/api/sticky-notes/batch", json={"updates": [{"id": NOTE_ID, "anchor_id": None, "anchor_text": None}]})

    assert resp.status_code == 200, resp.get_json()
    assert _stored(client) == (None, None)
