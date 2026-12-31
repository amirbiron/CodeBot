"""עוזר לטסט: שרת Redis זעיר ב-thread, כדי שהלקוח האמיתי של redis-py ידבר עם משהו גם כשאין Redis — כמו ב-``ci.yml``.

הוא לא שומר ערכים: ``GET`` תמיד עונה "אין", ולכן כל פונקציה בקאש רצה בפועל. הוא כן זוכר את השמות של המפתחות שנכתבו, ו-``SCAN``
מחזיר את כולם, כמו שסריקה של הקאש פוגשת גם את המפתחות של מגבלת הקצב. ו-:attr:`FakeRedis.commands` הוא כל פקודה שהגיעה: כך
טסט יכול להוכיח שמפתח באמת יצא ל-Redis, ולא רק שהוא לא נמצא במקום אחר.

פקודה שהוא לא מכיר מקבלת שגיאה, כמו פקודה לא מוכרת ב-Redis. הפרוטוקול: https://redis.io/docs/latest/develop/reference/protocol-spec/
"""

from __future__ import annotations

import socketserver
import threading
from typing import Dict, List

_REPLIES = {
    "PING": b"+PONG\r\n",
    "CLIENT": b"+OK\r\n",
    "SELECT": b"+OK\r\n",
    "SET": b"+OK\r\n",
    "SETEX": b"+OK\r\n",
    "GET": b"$-1\r\n",
    "TTL": b":600\r\n",
    "DEL": b":0\r\n",
    "EVALSHA": b":1\r\n",
}


class FakeRedis(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Connection)
        self.commands: List[List[str]] = []
        self.keys: Dict[str, None] = {}  # לפי סדר הכתיבה, בלי כפילויות
        self._answering = threading.Lock()  # כל חיבור ב-thread משלו: כתיבה באמצע ``SCAN`` הייתה מפילה את המעבר על המפתחות

    @property
    def url(self) -> str:
        return "redis://127.0.0.1:%d/0" % self.server_address[1]

    def answer(self, command: List[str]) -> bytes:
        with self._answering:
            return self._answer(command)

    def _answer(self, command: List[str]) -> bytes:
        self.commands.append(command)
        name = command[0].upper()
        if name in ("SET", "SETEX"):
            self.keys[command[1]] = None
        if name == "EVALSHA":  # EVALSHA <הסקריפט> <כמה מפתחות> <המפתחות> <שאר הארגומנטים>
            self.keys.update(dict.fromkeys(command[3:3 + int(command[2])]))
        if name == "SCAN":
            found = [key.encode("utf-8") for key in self.keys]
            return b"*2\r\n$1\r\n0\r\n*%d\r\n" % len(found) + b"".join(b"$%d\r\n%s\r\n" % (len(key), key) for key in found)
        return _REPLIES.get(name, b"-ERR unknown command\r\n")


class _Connection(socketserver.StreamRequestHandler):
    server: FakeRedis

    def handle(self) -> None:
        while True:
            header = self.rfile.readline()  # *<מספר הארגומנטים>
            if not header:
                return
            command = []
            for _ in range(int(header[1:])):
                size = int(self.rfile.readline()[1:])  # $<אורך בבתים>
                command.append(self.rfile.read(size + 2)[:-2].decode("utf-8", errors="replace"))
            self.wfile.write(self.server.answer(command))


def start() -> FakeRedis:
    server = FakeRedis()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
