"""שליחת טופס של הוובאפ כמו שדפדפן שולח אותו, מעל ה-test client.

הטופס נקרא מה-HTML שהשרת החזיר — ``method``, ``enctype``, ``action`` ושמות השדות — והערכים
מקודדים לפי HTML Living Standard. werkzeug כותב ערך כמו שהוא, ולכן טסט ששולח ``data=`` ביד
לא רואה את ה-CRLF שדפדפן מוסיף. הסבר מלא ב-``tests/test_save_preserves_content_webapp.py``.
"""

from __future__ import annotations

import io
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple


class FormReader(HTMLParser):
    """ה-``<form>`` עם ``id`` נתון, כפי שדפדפן היה מגיש אותו בלי JavaScript.

    שדות "מוצלחים" בלבד: ``input`` עם שם (תיבת סימון רק כשהיא מסומנת, בלי
    כפתורים), ``textarea``, ו-``select`` עם האפשרות המסומנת או הראשונה.
    ``input type=file`` נאסף בנפרד — בשליחה הוא חלק ריק עם ``filename=""``.
    """

    def __init__(self, form_id: str) -> None:
        super().__init__(convert_charrefs=True)
        self.form_id = form_id
        self.attrs: Optional[Dict[str, Optional[str]]] = None
        self.fields: List[Tuple[str, str]] = []
        self.textareas: set = set()
        self.file_inputs: List[str] = []
        self._inside = False
        self._textarea: Optional[List[Any]] = None
        self._select: Optional[List[Any]] = None
        self._option: Optional[List[Any]] = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and a.get("id") == self.form_id:
            self.attrs, self._inside = a, True
            return
        if not self._inside:
            return
        name = a.get("name")
        if tag == "input" and name:
            kind = (a.get("type") or "text").lower()
            if kind == "file":
                self.file_inputs.append(name)
            elif kind in ("checkbox", "radio"):
                if "checked" in a:
                    self.fields.append((name, a.get("value") or "on"))
            elif kind not in ("submit", "button", "image", "reset"):
                self.fields.append((name, a.get("value") or ""))
        elif tag == "textarea" and name:
            self._textarea = [name, []]
        elif tag == "select" and name:
            self._select = [name, []]
        elif tag == "option" and self._select is not None:
            self._option = [a.get("value"), "selected" in a, []]

    def handle_data(self, data):
        if self._textarea is not None:
            self._textarea[1].append(data)
        if self._option is not None:
            self._option[2].append(data)

    def handle_endtag(self, tag):
        if tag == "form" and self._inside:
            self._inside = False
        elif tag == "textarea" and self._textarea is not None:
            name, chunks = self._textarea
            value = "".join(chunks)
            # מפענח HTML מתעלם מ-LF אחד שבא מיד אחרי תג הפתיחה של textarea
            # (נמדד ב-Chromium 141, ב-PR #3469).
            if value.startswith("\n"):
                value = value[1:]
            self.fields.append((name, value))
            self.textareas.add(name)
            self._textarea = None
        elif tag == "option" and self._option is not None:
            value, selected, chunks = self._option
            self._select[1].append((value if value is not None else "".join(chunks).strip(), selected))
            self._option = None
        elif tag == "select" and self._select is not None:
            name, options = self._select
            chosen = next((v for v, sel in options if sel), options[0][0] if options else None)
            if chosen is not None:
                self.fields.append((name, chosen))
            self._select = None


def textarea_api_value(typed: str) -> str:
    """מה שה-textarea מחזיק אחרי הקלדה: בלי CR (נמדד ב-Chromium 141)."""
    return typed.replace("\r\n", "\n").replace("\r", "\n")


def browser_value(value: str) -> str:
    """HTML Living Standard, סעיף 4.10.22.8: כל CR ו-LF בודדים הופכים ל-CRLF."""
    return re.sub(r"\r\n|\r|\n", "\r\n", value)


def submit_like_a_browser(client, page_url: str, form_id: str, typed: Dict[str, str], files=None):
    """טוען את העמוד, קורא ממנו את הטופס, ומגיש אותו כמו דפדפן."""
    page = client.get(page_url)
    assert page.status_code == 200, page.status_code
    reader = FormReader(form_id)
    reader.feed(page.get_data(as_text=True))
    assert reader.attrs is not None, f"לא נמצא <form id={form_id}> בעמוד"
    assert (reader.attrs.get("method") or "get").lower() == "post"
    enctype = reader.attrs.get("enctype") or "application/x-www-form-urlencoded"
    # HTML Living Standard, אלגוריתם שליחת הטופס: "If action is the empty
    # string, let action be the URL of the form document."
    action = reader.attrs.get("action") or page_url

    names = [name for name, _ in reader.fields]
    assert len(names) == len(set(names)), f"שם שדה כפול בטופס: {names}"
    assert set(typed) <= set(names), f"הטופס אינו מחזיק את השדות {set(typed) - set(names)}"
    data: Dict[str, Any] = {}
    for name, value in reader.fields:
        value = typed.get(name, value)
        if name in reader.textareas:
            value = textarea_api_value(value)
        data[name] = browser_value(value)
    for name in reader.file_inputs:
        data[name] = (files or {}).get(name, (io.BytesIO(b""), ""))
    return client.post(action, data=data, content_type=enctype, follow_redirects=False)
