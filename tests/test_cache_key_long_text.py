"""טקסט ארוך לא נכנס כמו שהוא למפתח של ``@cached``: הדגשת קוד מקבלת גוף של קובץ כארגומנט, והמפתח היה באורך שלו.

הבדיקות עוברות דרך הדקורטור, מול הפולבק המקומי, וקוראות את המפתחות ממנו.
"""

import asyncio

import pytest

import cache_manager
from cache_manager import MAX_KEY_TEXT_CHARS, async_cached, cache, cached

LONG = "def f():\n    return 'סוד בתוך הקובץ'\n" * 200


@pytest.fixture(autouse=True)
def local_store(monkeypatch):
    store = {}
    monkeypatch.setattr(cache, "is_enabled", False)
    monkeypatch.setattr(cache_manager, "_local_cache_store", store)
    return store


def _counting(prefix="syntax_highlight"):
    calls = []

    @cached(expire_seconds=60, key_prefix=prefix)
    def fn(*args, **kwargs):
        calls.append(args)
        return len(calls)

    return fn


@pytest.mark.parametrize("args, kwargs", [
    ((LONG,), {}),
    ((7,), {"query": LONG}),
    (([LONG, LONG],), {}),
    (([{"code": LONG, "file_name": "a.py"}],), {}),
])
def test_long_text_is_not_in_the_key(local_store, args, kwargs):
    _counting()(*args, **kwargs)
    (key,) = local_store
    assert "סוד" not in key
    assert len(key) < 2 * MAX_KEY_TEXT_CHARS


def test_long_text_is_not_in_the_key_of_an_async_function(local_store):
    @async_cached(expire_seconds=60, key_prefix="syntax_highlight")
    async def fn(code):
        return 1

    asyncio.run(fn(LONG))
    (key,) = local_store
    assert "סוד" not in key


def test_the_same_long_text_hits_and_a_different_ending_does_not():
    fn = _counting()
    assert fn(LONG) == 1
    assert fn(LONG) == 1
    assert fn(LONG + "a") == 2
    assert fn(LONG + "b") == 3


def test_short_text_that_looks_like_the_key_of_a_long_one_is_a_different_entry(local_store):
    fn = _counting()
    assert fn(LONG) == 1
    (key,) = local_store
    lookalike = key.split(":", 2)[2]  # מה שהטקסט הארוך הפך אליו, אחרי הקידומת ושם הפונקציה
    assert len(lookalike) < MAX_KEY_TEXT_CHARS
    assert fn(lookalike) == 2
    assert fn(LONG) == 1


def test_long_text_that_cannot_be_encoded_still_gets_a_key():
    fn = _counting()
    assert fn(LONG + "\ud800") == 1
    assert fn(LONG + "\ud800") == 1
    assert fn(LONG + "\ud801") == 2


def test_text_up_to_the_limit_stays_readable(local_store):
    text = "x" * MAX_KEY_TEXT_CHARS
    _counting()(text)
    (key,) = local_store
    assert key.endswith(":" + text)


@pytest.mark.parametrize("invalidate", [
    lambda: cache.invalidate_user_cache(42),
    lambda: cache.invalidate_file_related("file-id", 42),
])
def test_clearing_a_user_removes_the_keys_with_long_text(local_store, invalidate):
    class Repository:
        id = "repository"

        @cached(expire_seconds=60, key_prefix="search_code")
        def search(self, user_id, query):
            return [query[:3]]

    repository = Repository()
    for user_id in (42, 43):
        repository.search(user_id, LONG)
        repository.search(user_id, "short")
    assert len(local_store) == 4

    invalidate()
    assert len(local_store) == 2
    assert all(":43:" in key for key in local_store)
