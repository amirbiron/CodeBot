"""הג'וב ``snippet_chunks_cleanup`` ב-``main.py``: מה נרשם להרצה כשהניקוי נכשל באמצע.

מאז שאצווה שנכשלה אינה עוצרת את שאר האצוות (``services/snippet_chunks_janitor.py``), ריצה שמסתיימת
ב-``ok=False`` עם ``reason: delete_failed`` כבר מחקה חלק. הג'וב זורק על ``ok=False`` — וזה נכון,
כדי שהריצה תירשם ככושלת — אבל עד התיקון שורת הסיכום נכתבה רק **אחרי** הבדיקה, ולכן בכשל היא לא
נכתבה, והמספר של מה שכן נמחק הלך לאיבוד. הג'וב נבנה כאן דרך ``setup_bot_data``, כמו ב-
``tests/test_main_cache_warming_scheduler_error_path.py``, והקולבק שנרשם הוא זה שרץ.
"""

import asyncio
import contextlib
import types

import pytest


class _JobQueue:
    """רושם כל ג'וב שמתוזמן, לפי שמו, ולא מריץ כלום."""

    def __init__(self):
        self.callbacks = {}

    def run_repeating(self, callback, *args, name=None, **kwargs):  # noqa: ARG002
        self.callbacks[name] = callback

    def __getattr__(self, attr):
        # ``run_daily``, ``run_once`` וכו' — הטסט צריך רק את ``run_repeating`` של הג'וב הזה.
        return lambda *a, **k: None


class _Tracker:
    def __init__(self):
        self.logs = []
        self.failed = None

    @contextlib.contextmanager
    def track(self, job_id, trigger="scheduled", user_id=None):  # noqa: ARG002
        run = types.SimpleNamespace(run_id="run-1")
        try:
            yield run
        except Exception as exc:
            self.failed = str(exc)
            raise

    def add_log(self, run_id, level, message, details=None):  # noqa: ARG002
        self.logs.append({"level": level, "message": message, "details": details})

    def skip_run(self, *a, **k):  # noqa: ARG002
        raise AssertionError("the job was skipped")


@pytest.fixture
def cleanup_job(monkeypatch):
    class _Bot:
        async def delete_my_commands(self):
            return None

        async def set_my_commands(self, *a, **k):  # noqa: ARG002
            return None

    class _App:
        job_queue = _JobQueue()
        bot = _Bot()
        bot_data = {}

    monkeypatch.delenv("DISABLE_BACKGROUND_CLEANUP", raising=False)
    monkeypatch.setenv("SNIPPET_CHUNKS_CLEANUP_ENABLED", "1")
    import main as m

    monkeypatch.setattr(m.config, "SEMANTIC_SEARCH_ENABLED", True, raising=False)
    app = _App()
    asyncio.run(m.setup_bot_data(app))
    callback = app.job_queue.callbacks.get("snippet_chunks_cleanup")
    assert callback is not None, sorted(k for k in app.job_queue.callbacks if k)

    tracker = _Tracker()
    import services.job_tracker as job_tracker

    monkeypatch.setattr(job_tracker, "get_job_tracker", lambda: tracker)
    return callback, tracker


def _run(callback):
    context = types.SimpleNamespace(job=types.SimpleNamespace(data={"trigger": "manual"}))
    return asyncio.run(callback(context))


def test_a_partial_deletion_is_logged_to_the_run_before_it_is_marked_failed(cleanup_job, monkeypatch):
    callback, tracker = cleanup_job
    import services.snippet_chunks_janitor as janitor

    summary = {"ok": False, "reason": "delete_failed", "deleted_chunks": 7, "orphan_snippets": 3,
               "chunk_groups": 10, "delete_failed_batches": 1}
    monkeypatch.setattr(janitor, "cleanup_orphan_snippet_chunks", lambda **_k: dict(summary))

    with pytest.raises(RuntimeError, match="delete_failed"):
        _run(callback)

    assert tracker.failed and "delete_failed" in tracker.failed
    [entry] = tracker.logs
    assert entry["level"] == "warning"
    # שדות האבחון בתוך ההודעה — היא מה שמסך הג'ובים וה-API של ההרצה מציגים.
    assert entry["message"] == (
        "Deleted 7 chunks from 3 orphan snippets (10 groups scanned); "
        "delete_failed_batches=1, reason=delete_failed"
    )
    # והסיכום המלא נשמר גם כרשומה מובנית עם ההרצה.
    assert entry["details"] == summary


def test_a_successful_run_logs_the_same_line_at_info(cleanup_job, monkeypatch):
    callback, tracker = cleanup_job
    import services.snippet_chunks_janitor as janitor

    monkeypatch.setattr(janitor, "cleanup_orphan_snippet_chunks", lambda **_k: {
        "ok": True, "deleted_chunks": 4, "orphan_snippets": 2, "chunk_groups": 9,
    })

    _run(callback)

    assert tracker.failed is None
    [entry] = tracker.logs
    assert entry["level"] == "info"
    assert entry["message"] == "Deleted 4 chunks from 2 orphan snippets (9 groups scanned)"
