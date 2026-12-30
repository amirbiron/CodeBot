"""Shared in-memory fake for the Mongo handles the tests drive.

Repo convention is hand-rolled fakes (no mongomock). Several suites need the
same duck-typed stand-in, so the collection semantics — filter matching
(``$ne``, ``$in``, ``$nin``, ``$exists``, the range operators, and ``$not`` over them; ``$or`` at
the top level), inclusion
and exclusion projections, ``find_one`` with pymongo's positional projection and ``sort``,
upsert with ``$setOnInsert``, ``$push`` with ``$each``/``$slice``, ``$unset``, ``$inc``,
a ``$slice`` projection,
``update_many``, ``delete_many``, ``bulk_write`` of ``ReplaceOne``, counting, and
the matched/modified/upserted/deleted counts and ``inserted_id`` the callers
read — live here in one place. An operator outside those sets raises
``NotImplementedError`` rather than matching everything or ignoring the
write. ``FakeTrackerDB`` is the ``DatabaseManager``
shape the job tracker reaches its collection through. The migration-script tests reach the DB as
``db.note_reminders`` and read ``db.name``, so ``FakeDB`` also answers
attribute access like a real ``Database`` handle.

``AsyncFakeCollection`` is the motor-shaped facade over the same object: the
jobs code awaits its writes and drains ``find`` with ``to_list``. It delegates,
so there is one matcher and one set of write semantics, not two that drift.

Dotted paths (``"prefs.schedule_key"``) are resolved into nested documents in
filters, ``$set`` and ``$unset`` — as Mongo does — because the webapp's Drive
code writes and claims single fields inside a sub-document. ``find_one_and_update``
runs under the collection's lock, so a test that fires it from several threads
measures what Mongo guarantees for a single document: one caller wins the match.

Usage::

    from tests._fake_mongo import FakeDB
    store = OAuthStore(FakeDB())
"""

from __future__ import annotations

import copy
import threading
from typing import Any

from pymongo.errors import DuplicateKeyError

_MISSING = object()


def _get_path(doc: dict, key: str) -> Any:
    """The value at ``key`` — a dotted path walks sub-documents — or ``_MISSING``."""
    current: Any = doc
    for part in str(key).split("."):
        if not isinstance(current, dict) or part not in current:
            return _MISSING
        current = current[part]
    return current


def _set_path(doc: dict, key: str, value: Any) -> None:
    parts = str(key).split(".")
    current = doc
    for part in parts[:-1]:
        nxt = current.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            current[part] = nxt
        current = nxt
    current[parts[-1]] = value


def _unset_path(doc: dict, key: str) -> None:
    parts = str(key).split(".")
    current: Any = doc
    for part in parts[:-1]:
        current = current.get(part) if isinstance(current, dict) else None
        if not isinstance(current, dict):
            return
    current.pop(parts[-1], None)


def _inc_path(doc: dict, key: str, by: Any) -> None:
    """``$inc`` as the MongoDB 8.0 manual describes it
    (https://www.mongodb.com/docs/v8.0/reference/operator/update/inc/): "If the field does not
    exist, $inc creates the field and sets the field to the specified value", and "Using the $inc
    operator on a field with a null value generates an error". The page says nothing about other
    non-numeric values, so the fake raises ``NotImplementedError`` there instead of guessing.
    """
    from pymongo.errors import WriteError

    current = _get_path(doc, key)
    if current is _MISSING:
        _set_path(doc, key, by)
    elif current is None:
        raise WriteError(f"Cannot apply $inc to the null field {key!r}")
    elif isinstance(current, (int, float)) and not isinstance(current, bool):
        _set_path(doc, key, current + by)
    else:
        raise _unsupported("$inc on a value of type", [type(current).__name__])


def _slice_specs(projection: dict) -> dict:
    """The ``{field: {"$slice": n}}`` entries of a projection, as ``{field: n}``.

    The MongoDB 8.0 manual (https://www.mongodb.com/docs/v8.0/reference/operator/projection/slice/):
    "The $slice projection by itself is considered an exclusion" — every other field comes back —
    and next to an inclusion only the included fields (and ``_id``) do; ``note_threads.load_comments``
    measured the same against ``mongod`` 8.0. Only an ``int`` count is implemented: the
    ``[skip, limit]`` form, and any other operator in a projection, raise.
    """
    slices = {}
    for field, spec in projection.items():
        if not isinstance(spec, dict):
            continue
        if set(spec) != {"$slice"} or not isinstance(spec["$slice"], int) or isinstance(spec["$slice"], bool):
            raise _unsupported("projection operator(s)", [str(k) for k in spec])
        slices[str(field)] = spec["$slice"]
    return slices


def _apply_slices(doc: dict, slices: dict) -> dict:
    """"Specify a positive number n to return the first n elements", "a negative number n to return
    the last n elements", and a count larger than the array returns all of it (the same page)."""
    for field, n in slices.items():
        value = doc.get(field)
        if isinstance(value, list):
            doc[field] = value[:n] if n >= 0 else value[n:]
    return doc


class _Res:
    """Mimics pymongo write results (only the fields our callers inspect).

    ``matched_count`` is what a guarded write reads: an update whose filter
    matched nothing is a rejection, not an error, and it is indistinguishable
    from success unless the caller counts.
    """

    def __init__(
        self,
        modified: int = 0,
        upserted: Any = None,
        deleted: int = 0,
        matched: int | None = None,
        inserted: Any = None,
    ) -> None:
        self.modified_count = modified
        self.upserted_id = upserted
        self.deleted_count = deleted
        self.matched_count = modified if matched is None else matched
        # ``Repository.save_code_snippet`` reads ``inserted_id`` to decide the
        # save happened; a result without it reads as a failed insert.
        self.inserted_id = inserted
        # ``ProductionBackend.create_upload`` refuses an unacknowledged insert
        # (``w=0``) — pymongo's ``_WriteResult.acknowledged``, ``False`` only
        # there (``pymongo/results.py``, 4.15.3). The fake's writes all happen.
        self.acknowledged = True


class _BulkRes:
    """pymongo's ``BulkWriteResult`` counts that the callers read (4.15.3, ``pymongo/results.py``)."""

    def __init__(self, matched: int = 0, upserted: int = 0, deleted: int = 0) -> None:
        self.matched_count = matched
        # The fake replaces whole documents, so every matched replacement counts as modified.
        self.modified_count = matched
        self.upserted_count = upserted
        self.deleted_count = deleted
        self.inserted_count = 0
        self.acknowledged = True


#: What the matcher and the writer implement. Anything else raises instead of
#: silently matching everything (or silently doing nothing): a test that reaches
#: the fake with ``$regex`` must fail loudly, not pass for the wrong reason.
QUERY_OPERATORS = frozenset({"$ne", "$in", "$nin", "$exists", "$lt", "$lte", "$gt", "$gte", "$not"})
#: Top-level operators of a filter. Only ``$or`` — ``$and``, ``$nor``, ``$expr`` and ``$where`` still raise.
TOP_LEVEL_QUERY_OPERATORS = frozenset({"$or"})
UPDATE_OPERATORS = frozenset({"$set", "$unset", "$push", "$setOnInsert", "$inc"})
PUSH_MODIFIERS = frozenset({"$each", "$slice"})


def _include_paths(doc, paths):
    """הכללה כמו במונגו, כולל נתיב עם נקודה: ``{"a.b": 1}`` מחזיר ``{"a": {"b": ...}}`` ולא את כל ``a`` — ולא כלום, כמו שהדמות עשתה עד כאן."""
    out = {}
    for path in paths:
        head, _, rest = path.partition(".")
        if head not in doc:
            continue
        if not rest:
            out[head] = doc[head]
        elif isinstance(doc[head], dict):
            out.setdefault(head, {}).update(_include_paths(doc[head], {rest}))
    return out


def _exclude_paths(doc, paths):
    """החרגה כמו במונגו, כולל נתיב עם נקודה: ``{"b.y": 0}`` מסיר רק את ``y`` מתוך ``b``.

    עותק ולא שינוי במקום: ``find_one_and_update`` מעביר לכאן את המסמך השמור עצמו.
    """
    out = copy.deepcopy(doc)
    for path in paths:
        _unset_path(out, path)
    return out


def _unsupported(kind: str, names) -> NotImplementedError:
    return NotImplementedError(
        f"tests/_fake_mongo.py does not implement the {kind} {sorted(names)}; "
        "add it to the fake (and to the operator set) so the test measures "
        "something, instead of matching every document or ignoring the write"
    )


class FakeCollection:
    """A minimal, list-backed stand-in for a pymongo collection."""

    def __init__(self) -> None:
        self.docs: list[dict] = []
        self._id = 0
        # writes that read-then-modify one document hold it, like Mongo's per-document atomicity
        self._lock = threading.RLock()

    def create_index(self, *a, **k):
        return "i"

    def with_options(self, codec_options=None, read_preference=None, write_concern=None,
                     read_concern=None):
        """pymongo's ``Collection.with_options``: a clone over the **same** documents.

        The keyword names are pymongo's (4.15.3, ``synchronous/collection.py``), so
        a caller that misspells one fails here as it would against a real
        collection. The options themselves change nothing in memory — there is
        one copy of the data and no replica to read from. The save path's
        read-back asks for ``ReadPreference.PRIMARY`` through this, and without
        it the read-back raised ``AttributeError`` against the fake.
        """
        return self

    def insert_one(self, d):
        self._id += 1
        d = dict(d)
        d.setdefault("_id", self._id)
        self.docs.append(d)
        return _Res(inserted=d["_id"])

    @staticmethod
    def _match(doc, q):
        top = [k for k in q if str(k).startswith("$") and k not in TOP_LEVEL_QUERY_OPERATORS]
        if top:  # $and / $nor / $expr / $where …
            raise _unsupported("query operator(s)", top)
        for k, v in q.items():
            if k == "$or":
                # Like Mongo: a non-empty array of filter documents. The document matches when one of
                # them does — and, as with any other key, together with the rest of ``q``.
                if not (isinstance(v, list) and v and all(isinstance(sub, dict) for sub in v)):
                    raise ValueError(f"$or must be a non-empty list of filter documents, got {v!r}")
                if not any(FakeCollection._match(doc, sub) for sub in v):
                    return False
                continue
            found = _get_path(doc, k)
            actual = None if found is _MISSING else found
            if isinstance(v, dict) and any(str(op).startswith("$") for op in v):
                unknown = [op for op in v if str(op).startswith("$") and op not in QUERY_OPERATORS]
                if unknown:
                    raise _unsupported("query operator(s)", unknown)
                # ``$ne: None`` treats a missing field as null (excluded), like Mongo.
                if "$ne" in v and actual == v["$ne"]:
                    return False
                if "$in" in v and actual not in v["$in"]:
                    return False
                if "$nin" in v and actual in v["$nin"]:
                    return False
                if "$exists" in v and bool(found is not _MISSING) is not bool(v["$exists"]):
                    return False
                if "$lte" in v and not (actual is not None and actual <= v["$lte"]):
                    return False
                if "$lt" in v and not (actual is not None and actual < v["$lt"]):
                    return False
                if "$gte" in v and not (actual is not None and actual >= v["$gte"]):
                    return False
                if "$gt" in v and not (actual is not None and actual > v["$gt"]):
                    return False
                # ``$not`` over operators of the set above, like Mongo: the field must not match
                # them, and a missing field does not match them — so it matches ``$not``
                # (``tests/test_first_steps_mongo.py`` checks ``$not: {$lt: ...}`` on a real
                # mongod). A regex or a bare value under ``$not`` is another form, and it raises.
                if "$not" in v:
                    inner = v["$not"]
                    if not (isinstance(inner, dict) and inner and all(str(op).startswith("$") for op in inner)):
                        raise _unsupported("$not form(s)", [repr(inner)])
                    if FakeCollection._match(doc, {k: inner}):
                        return False
            elif actual != v:
                return False
        return True

    def count_documents(self, q, *a, **k):
        return sum(1 for d in self.docs if self._match(d, q))

    def estimated_document_count(self):
        return len(self.docs)

    @staticmethod
    def _project(docs, projection):
        """Mongo's two projection shapes: inclusion (``{"a": 1}``) and exclusion (``{"code": 0}``).

        Honouring both matters: a caller that reads a field it did not ask for —
        or a field it asked away — passes against a fake that ignores the
        projection and fails for real. Until this was added the fake ignored
        exclusion, so ``{"code": 0}`` still returned ``code``: the public share
        page read its document without ``code`` and showed shares made by the
        bot as an empty page in production (#2235), while every test of it
        against this fake saw the full content.

        Measured against ``mongod`` 7.0.14 locally, and the same ``$project``
        against the production cluster (8.0): ``_id`` comes back unless it is
        asked away (``{"a": 1, "_id": 0}`` → ``{"a": 1}``), and mixing an
        inclusion with an exclusion of any other field is rejected —
        ``OperationFailure`` 31254, "Cannot do exclusion on field code in
        inclusion projection".
        """
        if not projection:
            return docs
        slices = _slice_specs(projection)
        plain = {f: on for f, on in projection.items() if f not in slices}
        keep = {str(f) for f, on in plain.items() if on}
        drop = {str(f) for f, on in plain.items() if not on}
        if keep:
            mixed = sorted(drop - {"_id"})
            if mixed:
                from pymongo.errors import OperationFailure

                raise OperationFailure(
                    f"Cannot do exclusion on field {mixed[0]} in inclusion projection",
                    code=31254,
                )
            if "_id" not in drop:
                keep.add("_id")
            projected = [_include_paths(d, keep | set(slices)) for d in docs]
        else:
            projected = [_exclude_paths(d, drop) for d in docs]
        return [_apply_slices(d, slices) for d in projected]

    def find(self, q, projection=None, *a, **k):
        docs = [copy.deepcopy(d) for d in self.docs if self._match(d, q)]
        return _FakeCursor(self._project(docs, projection))

    def update_many(self, q, u):
        modified = 0
        for d in self.docs:
            if self._match(d, q):
                self._apply(d, u)
                modified += 1
        return _Res(modified=modified)

    def find_one(self, q=None, projection=None, *a, sort=None, **k):
        """pymongo's shape: the projection is the **second positional** argument,
        and ``sort`` is a list of ``(key, direction)`` pairs.

        The repository's save path uses both — ``find_one(query, {"version": 1},
        sort=[("version", -1)])`` — so a fake that took only the query would
        raise ``TypeError`` there, and the save would report failure. As in
        Mongo, the sort runs before the projection, and a missing or ``None``
        field sorts lowest.
        """
        matches = [d for d in self.docs if self._match(d, q or {})]
        for key, direction in reversed(list(sort or [])):
            matches.sort(
                key=lambda d: (d.get(key) is not None, d.get(key)),
                reverse=int(direction) < 0,
            )
        if not matches:
            return None
        # Return an independent copy (like real pymongo) so a caller mutating the
        # result — e.g. oauth_store popping "_id" — can't corrupt stored docs.
        return self._project([copy.deepcopy(matches[0])], projection)[0]

    @staticmethod
    def _apply(doc, u, inserting=False):
        """``$setOnInsert`` writes only when the update inserts (an upsert that matched
        nothing), as in Mongo; on an existing document it is a no-op."""
        unknown = [op for op in u if op not in UPDATE_OPERATORS]
        if unknown:  # $inc / $addToSet / $pull …
            raise _unsupported("update operator(s)", unknown)
        if inserting:
            for field, value in u.get("$setOnInsert", {}).items():
                _set_path(doc, field, value)
        for field, value in u.get("$set", {}).items():
            _set_path(doc, field, value)
        for field in u.get("$unset", {}):
            _unset_path(doc, field)
        for field, by in (u.get("$inc") or {}).items():
            _inc_path(doc, field, by)
        for field, spec in (u.get("$push") or {}).items():
            current = list(doc.get(field) or [])
            if isinstance(spec, dict) and "$each" in spec:
                modifiers = [m for m in spec if str(m).startswith("$") and m not in PUSH_MODIFIERS]
                if modifiers:  # $position / $sort
                    raise _unsupported("$push modifier(s)", modifiers)
                current.extend(spec["$each"])
                slice_n = spec.get("$slice")
                if isinstance(slice_n, int) and slice_n < 0:
                    current = current[slice_n:]
                elif isinstance(slice_n, int):
                    current = current[:slice_n]
            else:
                current.append(spec)
            doc[field] = current

    def update_one(self, q, u, upsert=False):
        with self._lock:
            for d in self.docs:
                if self._match(d, q):
                    self._apply(d, u)
                    return _Res(modified=1, matched=1)
            if upsert:
                # The new document is seeded from plain equality keys only. A top-level operator
                # (``$or``) raises instead of being written into it as a field named ``$or``.
                seed_ops = [k for k in q if str(k).startswith("$")]
                if seed_ops:
                    raise _unsupported("upsert seed from top-level operator(s)", seed_ops)
                self._id += 1
                nd = {"_id": self._id}
                for k, v in q.items():
                    if not isinstance(v, dict):
                        _set_path(nd, k, v)
                # ``_id`` is unique in every collection, without an index anyone has to create. A filter
                # that rules out the existing document (``{"_id": x, "count": {"$lt": 5}}``) therefore does
                # not create a second one: the server rejects the upsert, and code counts on that.
                if "_id" in q and any(d.get("_id") == nd["_id"] for d in self.docs):
                    raise DuplicateKeyError(f"E11000 duplicate key error: _id {nd['_id']!r}", 11000)
                self._apply(nd, u, inserting=True)
                self.docs.append(nd)
                return _Res(upserted=nd["_id"], matched=0)
            return _Res(matched=0)

    def find_one_and_update(self, q, u, projection=None, sort=None, upsert=False,
                            return_document=False, **_kw):
        """pymongo's shape (4.15.3, ``synchronous/collection.py``): ``None`` when nothing
        matches and no upsert, the document **before** the update by default, the one
        after when ``return_document`` is ``ReturnDocument.AFTER`` (``True``).

        The match and the write happen under one lock, so two threads racing for the
        same document cannot both match it — the guarantee a single-use claim relies on.
        """
        if sort:
            raise _unsupported("find_one_and_update option(s)", ["sort"])
        with self._lock:
            for d in self.docs:
                if self._match(d, q):
                    before = copy.deepcopy(d)
                    self._apply(d, u)
                    chosen = copy.deepcopy(d) if return_document else before
                    return self._project([chosen], projection)[0]
            if not upsert:
                return None
            res = self.update_one(q, u, upsert=True)
            created = next(d for d in self.docs if d.get("_id") == res.upserted_id)
            return self._project([copy.deepcopy(created)], projection)[0] if return_document else None

    def delete_one(self, q):
        for i, d in enumerate(self.docs):
            if self._match(d, q):
                self.docs.pop(i)
                return _Res(deleted=1)
        return _Res()

    def delete_many(self, q):
        with self._lock:
            kept = [d for d in self.docs if not self._match(d, q)]
            deleted = len(self.docs) - len(kept)
            self.docs[:] = kept
        return _Res(deleted=deleted)

    def bulk_write(self, requests, ordered=True, **_kw):
        """pymongo's ``bulk_write``, for ``ReplaceOne`` — the operation this repo's writers send.

        The fields are read from pymongo's own operation object (``_filter``, ``_doc``,
        ``_upsert`` — ``pymongo/operations.py``, 4.15.3), so a test builds the request
        exactly as production does. Any other operation type raises.
        """
        from pymongo import ReplaceOne

        matched = upserted = 0
        with self._lock:
            for op in requests:
                if not isinstance(op, ReplaceOne):
                    raise _unsupported("bulk_write operation(s)", [type(op).__name__])
                replacement = copy.deepcopy(op._doc)
                for index, doc in enumerate(self.docs):
                    if self._match(doc, op._filter):
                        replacement.setdefault("_id", doc["_id"])
                        self.docs[index] = replacement
                        matched += 1
                        break
                else:
                    if op._upsert:
                        if "_id" not in replacement:
                            self._id += 1
                            replacement["_id"] = op._filter.get("_id", self._id)
                        self.docs.append(replacement)
                        upserted += 1
        return _BulkRes(matched=matched, upserted=upserted)


class _FakeCursor:
    """Iteration plus ``limit``/``sort`` — what a pass over a filter uses."""

    def __init__(self, docs: list[dict]) -> None:
        self._docs = docs

    def skip(self, n):
        self._docs = self._docs[n:]
        return self

    def limit(self, n):
        self._docs = self._docs[: max(0, int(n))]
        return self

    def sort(self, key, direction=1):
        if isinstance(key, (list, tuple)):
            # ``sort([(key, direction), ...])``, כמו ב-pymongo (``SharedThemeService.get_all_active``): מיון יציב לפי
            # המפתח האחרון קודם. שדה חסר (``None``) לפני כל ערך, כמו ``null`` במונגו, ובלי להשוות ``None`` לערך.
            for k, d in reversed(list(key)):
                self._docs.sort(key=lambda doc, k=k: (doc.get(k) is not None, doc.get(k)), reverse=int(d) < 0)
            return self
        self._docs.sort(key=lambda d: d.get(key), reverse=int(direction) < 0)
        return self

    def __iter__(self):
        return iter(self._docs)


class AsyncFakeCollection:
    """Motor-shaped facade over :class:`FakeCollection`.

    Motor's surface differs from pymongo's in exactly two ways the jobs code
    touches: the writes are awaitable, and ``find`` returns a cursor drained
    with ``to_list``. The filter matching, the projection and the write
    semantics stay in one place — this only changes how they are reached, so
    a fix to the matcher cannot apply to one half and miss the other.
    """

    def __init__(self, sync: "FakeCollection | None" = None) -> None:
        self.sync = sync if sync is not None else FakeCollection()

    @property
    def docs(self):
        return self.sync.docs

    def find(self, q, projection=None, *a, **k):
        return _AsyncFakeCursor(self.sync.find(q, projection, *a, **k))

    async def update_one(self, q, u, upsert=False):
        return self.sync.update_one(q, u, upsert=upsert)

    async def find_one(self, q):
        return self.sync.find_one(q)

    async def insert_one(self, d):
        return self.sync.insert_one(d)


class _AsyncFakeCursor:
    """``limit`` then ``to_list`` — the shape motor callers use."""

    def __init__(self, cursor: _FakeCursor) -> None:
        self._cursor = cursor

    def limit(self, n):
        self._cursor.limit(n)
        return self

    def sort(self, key, direction=1):
        self._cursor.sort(key, direction)
        return self

    async def to_list(self, length=None):
        docs = list(self._cursor)
        if length is not None:
            docs = docs[: max(0, int(length))]
        return docs


class FakeTrackerDB:
    """The ``db.client[db_name]["job_runs"]`` shape ``JobTracker`` reaches its
    collection through — a ``DatabaseManager`` stand-in. ``runs`` is the same
    collection object, for reading a write back. To inject a misbehaving
    collection, assign into ``db.c["job_runs"]`` before the tracker's first
    write.
    """

    def __init__(self, name: str = "test") -> None:
        self.db = FakeDB(name)
        self.client = {name: self.db}
        self.db_name = name

    @property
    def runs(self) -> "FakeCollection":
        return self.db["job_runs"]


class FakeDB:
    """Duck-typed ``db[name]`` / ``db.name`` handle returning per-name FakeCollections."""

    def __init__(self, name: str = "fake_db") -> None:
        self.c: dict[str, FakeCollection] = {}
        self.name = name

    def __getitem__(self, name):
        return self.c.setdefault(name, FakeCollection())

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self[name]
