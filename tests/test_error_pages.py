"""עמודי השגיאה של הוובאפ — מה המבקר מקבל כשעמוד או קובץ חסרים, וכשראוט קורס.

הבקשות עוברות דרך ``wa.app`` במצב שהייצור רץ בו (:func:`wa`): במצב בדיקות Flask זורק את החריגה החוצה, במקום לקרוא ל-handler של ה-500. קריסה של עמוד השגיאה עצמו יוצאת מהאפליקציה גם כאן, ולכן היא מפילה את הטסט — בייצור gunicorn היה עונה עליה ב-500 ריק.
"""

from __future__ import annotations

from html.parser import HTMLParser

import pytest
from _standalone_page import VISITORS, count_database_calls, parse, visitor
from flask import got_request_exception
from werkzeug.exceptions import InternalServerError, NotFound


@pytest.fixture
def wa(monkeypatch):
    import webapp.app as webapp_app

    for key in ("TESTING", "DEBUG", "PROPAGATE_EXCEPTIONS"):
        monkeypatch.setitem(webapp_app.app.config, key, False)
    return webapp_app


def _view_raising(error: type[Exception]):
    def view(*_args, **_kwargs):
        raise error

    return view


def _path_of(wa, endpoint: str) -> str:
    """הכתובת לפי הראוטר, כך ש-endpoint שנוסף לרשימה נבדק מעצמו."""
    with wa.app.test_request_context():
        return wa.url_for(
            endpoint, **({"filename": "css/about.css"} if endpoint == "static" else {})
        )


class _LinksInsideButtons(HTMLParser):
    """הקישורים שנמצאים בתוך ``<button>`` פתוח. הדפדפן מתעלם מ-``</a>`` שאין לו ``<a>``, ולכן כפתור שנסגר כך נשאר פתוח ובולע את מה שאחריו."""

    def __init__(self) -> None:
        super().__init__()
        self.open_buttons = 0
        self.found: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "button":
            self.open_buttons += 1
        elif tag == "a" and self.open_buttons:
            self.found.append(dict(attrs).get("href") or "")

    def handle_endtag(self, tag):
        if tag == "button":
            self.open_buttons -= 1


@pytest.mark.parametrize("kind", VISITORS)
def test_a_missing_static_file_gets_a_short_404_without_the_database(wa, monkeypatch, kind):
    calls = count_database_calls(wa, monkeypatch)

    resp = visitor(wa, kind).get("/static/js/utils/utils/animations.js")

    assert (resp.status_code, resp.mimetype) == (404, "text/plain")
    assert "לא נמצא" in resp.get_data(as_text=True)
    assert calls == []
    # בלי הכותרת, מטמון רשאי לשמור 404 ולהמשיך לענות בו גם אחרי שהקובץ עלה (RFC 9110, סעיף 15.5.5)
    assert resp.headers["Cache-Control"] == "no-cache"


@pytest.mark.parametrize("path", ["/static/css/about.css", "/favicon.ico"])
def test_every_route_that_serves_a_static_file_answers_the_same_way(
    wa, monkeypatch, tmp_path, path
):
    """הכתובות שהדפדפן מבקש, ולא ``STATIC_FILE_ENDPOINTS``: רשימה שנבדקת מול עצמה לא תופסת ראוט שנפל ממנה."""
    client = visitor(wa, "guest")
    with client.get(path) as file:
        assert file.status_code == 200, file.status_code
    monkeypatch.setattr(wa.app, "static_folder", str(tmp_path))

    resp = client.get(path)

    assert (resp.status_code, resp.mimetype) == (404, "text/plain")


def test_a_missing_page_still_gets_the_designed_404(wa):
    resp = visitor(wa, "guest").get("/no-such-page")

    assert (resp.status_code, resp.mimetype) == (404, "text/html")
    assert "הדף שחיפשת לא נמצא" in parse(resp).visible


@pytest.mark.parametrize(
    "error, status, text",
    [
        (RuntimeError, 500, "אופס! משהו השתבש"),
        (InternalServerError, 500, "אופס! משהו השתבש"),
        (NotFound, 404, "הדף שחיפשת לא נמצא"),
    ],
    ids=["crash", "abort 500", "abort 404"],
)
def test_a_failing_visitor_independent_page_shows_the_designed_error_page(
    wa, monkeypatch, error, status, text
):
    """``inject_globals`` נותן לעמודים האלה רק את ``static_version``, אבל עמוד השגיאה יורש מ-``base.html`` וצריך את כולם — כולל ההעדפה של המבקר, שנבדקת כאן בגודל הגופן. כל שורה עוברת ב-handler אחר."""
    # המסד לא זמין, כי תקלה שלו היא סיבה סבירה לעמוד שגיאה, והעמוד צריך לעלות גם אז
    count_database_calls(wa, monkeypatch)
    # חריגה שאף handler לא טיפל בה, כולל קריסה של עמוד השגיאה עצמו. לסיגנל הזה סנטרי מאזין (``sentry_sdk/integrations/flask.py``). כשה-handler הכללי קורס, זה של ה-500 עוד מציל את התשובה, ולכן בלי הבדיקה הזו הקריסה לא הייתה נראית
    escaped: list[Exception] = []

    def record(_app, exception, **_extra):
        escaped.append(exception)

    # קובץ שחסר מקבל 404 קצר, ולכן אין לו עמוד מעוצב לבדוק
    endpoints = wa.VISITOR_INDEPENDENT_ENDPOINTS - (
        wa.STATIC_FILE_ENDPOINTS if status == 404 else set()
    )

    for endpoint in sorted(endpoints):
        path = _path_of(wa, endpoint)
        monkeypatch.setitem(wa.app.view_functions, endpoint, _view_raising(error))
        client = visitor(wa, "logged in")
        client.set_cookie("ui_font_scale", "1.2")

        with got_request_exception.connected_to(record, wa.app):
            resp = client.get(path)

        assert escaped == [], endpoint
        assert (resp.status_code, resp.mimetype) == (status, "text/html"), endpoint
        assert text in parse(resp).visible, endpoint
        assert 'id="uiFont" data-scale="1.20"' in resp.get_data(as_text=True), endpoint


@pytest.mark.parametrize("path, status", [("/no-such-page", 404), ("/privacy", 500)])
def test_the_buttons_of_an_error_page_do_not_swallow_its_links(wa, monkeypatch, path, status):
    if status == 500:
        with wa.app.test_request_context(path) as ctx:
            monkeypatch.setitem(
                wa.app.view_functions,
                ctx.request.endpoint,
                _view_raising(RuntimeError),
            )

    resp = visitor(wa, "guest").get(path)
    page = _LinksInsideButtons()
    page.feed(resp.get_data(as_text=True))

    assert resp.status_code == status
    assert page.found == []
