"""האינדקס של המכסות בעורך הציבורי מוצהר בעלייה, ובמפרט המלא. בלעדיו המונים של כתובות נשארים במסד לתמיד, בזמן שמדיניות
הפרטיות אומרת שהם נמחקים אחרי יומיים. מה שהשרת יוצר ממנו — ``tests/test_editor_ai_quota_mongo.py``."""

from __future__ import annotations

import types

from database.manager import DatabaseManager
from editor_ai_collections import USAGE_COLLECTION


class _Coll:
    def create_indexes(self, indexes):
        return None

    def list_indexes(self):
        return []


class _DB:
    def __getitem__(self, name):
        return _Coll()


def test_startup_requests_the_ttl_with_the_full_spec():
    requested = []
    names = ("collection", "large_files_collection", "backup_ratings_collection", "internal_shares_collection",
             "community_library_collection", "snippets_collection")
    fake = types.SimpleNamespace(
        db=_DB(), **{name: _Coll() for name in names},
        safe_create_index=lambda collection, keys, **kwargs: requested.append((collection, list(keys), kwargs)) or True,
    )
    DatabaseManager._create_indexes(fake)
    [(keys, kwargs)] = [(k, kw) for collection, k, kw in requested if collection == USAGE_COLLECTION]
    assert keys == [("created_at", 1)]
    assert kwargs["expire_after_seconds"] == 2 * 24 * 60 * 60 and kwargs["enforce"] is True


def test_a_failed_index_is_reported_as_an_error(monkeypatch):
    events = []
    monkeypatch.setitem(DatabaseManager._create_declared_indexes.__globals__, "emit_event",
                        lambda event, severity="info", **fields: events.append((event, severity, fields)))
    assert DatabaseManager._create_editor_ai_indexes(None, lambda *a, **k: False) == {"editor_ai_daily_usage_ttl": False}
    assert events == [("db_editor_ai_index_missing", "error",
                       {"collection": USAGE_COLLECTION, "index_name": "editor_ai_daily_usage_ttl"})]
