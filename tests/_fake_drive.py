"""Google Drive מדומה **ברמת ה-HTTP**, לבדיקות של ``services/google_drive_service.py``.

הלקוח של גוגל נשאר האמיתי (google-api-python-client): הוא בונה את הכתובת, בודק את שמות הפרמטרים מול ``drive.v3.json``, ומריץ את ההעלאה בחלקים. מוחלפת רק הפונקציה שיוצרת את החיבור (``gds.build_http``). דמה של ``service.files()`` הייתה מקבלת כל שם פרמטר, וכך גם שאילתה שגוגל היה דוחה.

``q`` מפורש לפי הדקדוק המתועד (https://developers.google.com/workspace/drive/api/guides/search-files), ורק התנאים שהקוד משתמש בהם: תנאי אחר הוא ``AssertionError``, ולא "תואם הכול". תשובה מכילה רק את השדות שהתבקשו ב-``fields``, כמו אצל גוגל.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import httplib2

FOLDER_MIME = "application/vnd.google-apps.folder"

_QUOTED = r"'((?:[^'\\]|\\.)*)'"
_CLAUSES = (
    (re.compile(rf"name = {_QUOTED}"), lambda f, m: f["name"] == _unquote(m[1])),
    (re.compile(rf"mimeType = {_QUOTED}"), lambda f, m: f["mimeType"] == _unquote(m[1])),
    (re.compile(rf"{_QUOTED} in parents"), lambda f, m: _unquote(m[1]) in f["parents"]),
    (re.compile(r"trashed = (true|false)"), lambda f, m: f["trashed"] is (m[1] == "true")),
    (
        re.compile(rf"appProperties has {{ key={_QUOTED} and value={_QUOTED} }}"),
        lambda f, m: f.get("appProperties", {}).get(_unquote(m[1])) == _unquote(m[2]),
    ),
)


def _unquote(text):
    return re.sub(r"\\(.)", r"\1", text)


def _matches(file, query):
    rest = query
    while rest:
        for pattern, check in _CLAUSES:
            m = pattern.match(rest)
            if m:
                if not check(file, m):
                    return False
                rest = rest[m.end():]
                break
        else:
            raise AssertionError(f"תנאי שהדמה לא מכירה ב-q: {rest!r}")
        if rest:
            assert rest.startswith(" and "), f"מפריד לא צפוי ב-q: {rest!r}"
            rest = rest[len(" and "):]
    return True


def _iso(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


class FakeDrive:
    """חשבון Drive אחד. ``files`` לפי מזהה, ו-``requests`` הוא יומן הבקשות: ``(פעולה, מזהה או q)``."""

    def __init__(self, *, now=None, page_size=1000):
        self.files = {}
        self.requests = []
        self.https = []
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.page_size = page_size
        #: ``fail(op, target)`` מחזיר ``None``, חריגה לזריקה (תקלת רשת), או ``(status, reason)``.
        self.fail = lambda op, target: None
        self._uploads = {}
        self._next = 1

    # -- מצב --

    def add(self, *, name="file.zip", parent="root", created=None, size=1024, mime="application/zip", properties=None, trashed=False, file_id=None):
        file_id = file_id or f"file-{self._next}"
        self._next += 1
        self.files[file_id] = {
            "id": file_id, "name": name, "mimeType": mime, "parents": [parent], "trashed": trashed,
            "createdTime": _iso(created or self.now()), "webViewLink": f"https://drive.google.com/file/{file_id}",
            **({"size": str(size)} if mime != FOLDER_MIME else {}),
            **({"appProperties": dict(properties)} if properties else {}),
        }
        return file_id

    def folder(self, name, **kw):
        return self.add(name=name, mime=FOLDER_MIME, **kw)

    def active(self, parent):
        return [f["id"] for f in self.files.values() if parent in f["parents"] and not f["trashed"]]

    def ops(self, *names):
        return [entry for entry in self.requests if entry[0] in names]

    # -- HTTP --

    def http(self):
        """תחליף ל-``build_http``: אובייקט חיבור חדש בכל קריאה, כמו שם."""
        connection = _Http(self)
        self.https.append(connection)
        return connection

    def handle(self, uri, method, body):
        url = urlparse(uri)
        query = {key: values[0] for key, values in parse_qs(url.query, keep_blank_values=True).items()}
        path = url.path
        if path.startswith("/resumable/"):
            return self._finish_upload(path.rsplit("/", 1)[1], body)
        if path == "/upload/drive/v3/files" and method == "POST":
            metadata = json.loads(body)
            return self._gate("create", metadata["name"]) or self._start_upload(metadata, query)
        if path == "/drive/v3/files" and method == "GET":
            return self._gate("list", query["q"]) or self._list(query)
        if path == "/drive/v3/files" and method == "POST":
            metadata = json.loads(body)
            return self._gate("create", metadata["name"]) or self._created(metadata, query)
        m = re.fullmatch(r"/drive/v3/files/([^/]+)", path)
        assert m, f"נתיב שהדמה לא מכירה: {method} {path}"
        file_id = m[1]
        op = {"GET": "get", "PATCH": "update", "DELETE": "delete"}[method]
        refused = self._gate(op, file_id)
        if refused:
            return refused
        if file_id not in self.files:
            return _error(404, "notFound")
        if op == "delete":
            del self.files[file_id]
            return 204, b""
        if op == "update":
            self.files[file_id].update(json.loads(body))
        return 200, _json(_only(self.files[file_id], query.get("fields", "id")))

    def _gate(self, op, target):
        self.requests.append((op, target))
        refusal = self.fail(op, target)
        if refusal is None:
            return None
        if isinstance(refusal, BaseException):
            raise refusal
        return _error(*refusal)

    def _list(self, query):
        rows = [f for f in self.files.values() if _matches(f, query["q"])]
        size = min(self.page_size, int(query.get("pageSize", 100)))
        start = int(query.get("pageToken", 0))
        answer = {"files": rows[start:start + size]}
        if start + size < len(rows):
            answer["nextPageToken"] = str(start + size)
        fields = query["fields"]
        inner = re.search(r"files\(([^)]*)\)", fields)[1]
        out = {"files": [_only(f, inner) for f in answer["files"]]}
        # גוגל מחזיר nextPageToken רק למי שביקש אותו
        if "nextPageToken" in answer and "nextPageToken" in fields:
            out["nextPageToken"] = answer["nextPageToken"]
        return 200, _json(out)

    def _created(self, metadata, query, size=0):
        file_id = self.add(
            name=metadata["name"], parent=metadata.get("parents", ["root"])[0], size=size,
            mime=metadata.get("mimeType", "application/zip"), properties=metadata.get("appProperties"),
        )
        return 200, _json(_only(self.files[file_id], query.get("fields", "id")))

    def _start_upload(self, metadata, query):
        token = str(len(self._uploads) + 1)
        self._uploads[token] = (metadata, query)
        return 200, b"", {"location": f"https://www.googleapis.com/resumable/{token}"}

    def _finish_upload(self, token, body):
        metadata, query = self._uploads[token]
        refused = self._gate("chunk", metadata["name"])
        if refused:
            return refused
        data = body if isinstance(body, bytes) else body.read()
        return self._created(metadata, query, size=len(data))


class _Http:
    def __init__(self, drive):
        self.drive = drive
        self.calls = 0

    def request(self, uri, method="GET", body=None, headers=None, redirections=None, connection_type=None, **_kw):
        self.calls += 1
        status, content, *rest = self.drive.handle(uri, method, body)
        return httplib2.Response({"status": str(status), "content-type": "application/json", **(rest[0] if rest else {})}), content

    def close(self):
        pass


def _only(file, fields):
    wanted = [name.strip() for name in fields.split(",")]
    return {name: file[name] for name in wanted if name in file}


def _json(value):
    return json.dumps(value).encode("utf-8")


def _error(status, reason):
    return status, _json({"error": {"code": status, "message": "message from Google", "errors": [{"domain": "global", "reason": reason}]}})
