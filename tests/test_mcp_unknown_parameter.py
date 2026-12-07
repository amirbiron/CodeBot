"""ארגומנט ששמו אינו פרמטר של הכלי — מסורב לפני שגוף הכלי רץ, ולא נזרק בשקט (#3484).

עד התיקון ה-SDK השאיר מפתח כזה במילון, ומודל הארגומנטים של pydantic זרק אותו בוולידציה
(``extra`` ברירת המחדל, ``"ignore"``). הכלי רץ כאילו הארגומנט לא נשלח, וענה ``ok: true``:
``secton`` במקום ``section`` החזיר מפת כותרות, ``outline=true`` ל-``codekeeper_get_file``
קרא טווח או קובץ מלא, ושער כתיבה בשם שגוי (``expected_content_sha256``,
``expected_unicode_escapes``) כתב בלי לבדוק. התיקון: ``AdminAwareFastMCP.call_tool``
(``mcp_server/server.py``) עונה ``unknown_parameter`` עם ``parameters`` ו-``allowed``.

**כל טסט כאן עובר דרך ``call_tool``** — ב-session אמיתי של הפרוטוקול כשהזהות משנה משהו
(כלי אדמין, מגבלת הקצב), ופעם אחת דרך ``POST /mcp`` של האפליקציה המלאה. **הזהות אמיתית
ולא מוחלפת**: ``get_access_token`` מחזיר טוקן עם ``subject``, ורשימת האדמינים היא
``ADMIN_USER_IDS`` של התצורה — כך ``current_user_id``, ``is_admin_user`` ו-
``require_admin`` רצים כמו בייצור.

**ריצת בקרה.** על הקוד שלפני התיקון (``374588c``) נופלת כל בדיקה כאן, חוץ מארבע שאמורות
לעבור בשני המצבים, כי הן שומרות על מה שלא השתנה: ``context`` עובר בכל כלי, עם PostHog כבוי
ודלוק (שם גם ``get_more_tools`` עובד) — עד התיקון כי המפתח נזרק, ומעכשיו כי הוא ברשימה;
קורא שאינו אדמין מקבל ``admin_only``; והשומר המבני מסוגל ליפול על כלי שעוקף את
``add_tool``. לכן הן אינן נשענות על אף שם שנוסף בתיקון. המוטציות שהורצו על עותק, והטסט
שכל אחת מהן הפילה — בגוף ה-PR.
"""

from __future__ import annotations

import functools
import json
import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Annotated, Any

import pytest

pytest.importorskip("mcp")

from mcp.server.fastmcp import Context  # noqa: E402
from mcp.shared.memory import create_connected_server_and_client_session  # noqa: E402
from pydantic import AliasChoices, ConfigDict, Field  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _mcp_apps import PatTokens, oauth_app, tool_call_over_http  # noqa: E402

import mcp_server.server as srv  # noqa: E402
from mcp_server import analytics, handlers, read_batch  # noqa: E402

USER = 7
#: שם שאינו פרמטר של אף כלי, ואינו קרוב לאף אחד מהם — כדי ש-``did_you_mean`` לא יופיע.
STRAY = "not_a_parameter_of_this_tool"
TOKEN = "ckmcp_unknown_parameter_test"


# ---------------------------------------------------------------------------
# עזרים
# ---------------------------------------------------------------------------


class _Untouchable:
    """backend שרושם כל ניסיון לגעת בו, וזורק.

    ``touched`` הוא הראיה ל"שום דבר לא נקרא ולא נכתב": ה-backend הוא המסלול היחיד של
    גוף כלי אל האחסון, ולכן גוף שלא נגע בו לא קרא ולא כתב.
    """

    def __init__(self) -> None:
        self.touched: list[str] = []

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        self.touched.append(name)
        raise AssertionError(f"a tool body reached the backend: {name}")


def _identity(monkeypatch, *, admin: bool, scopes=("read", "write")) -> None:
    """הזהות של הבקשה כמו שהיא מגיעה בייצור: טוקן עם ``subject``, ורשימת אדמינים מהתצורה."""
    import mcp.server.auth.middleware.auth_context as auth_context
    from config import config as cfg

    token = SimpleNamespace(subject=str(USER), scopes=list(scopes))
    monkeypatch.setattr(auth_context, "get_access_token", lambda: token)
    monkeypatch.setattr(cfg, "ADMIN_USER_IDS", [USER] if admin else [], raising=False)


def _build(monkeypatch, *, backend=None, repo_backend=None, admin: bool = True,
           rate_limit_per_minute: int = 0):
    """שרת MCP אמיתי (``build_mcp``) עם כל הכלים שלו, וזהות של אדמין או של משתמש רגיל.

    ``ENVIRONMENT=production``: ``build_mcp`` קורא ל-``instrument_mcp_server``, שזורק מחוץ
    לפרודקשן בלי קונפיגורציית PostHog. ``rate_limit_per_minute=0`` — המתג שמכבה את המגביל,
    כי ב-session יש זהות, ועשרות קריאות בטסט אחד היו נחסמות.
    """
    monkeypatch.setenv("ENVIRONMENT", "production")
    _identity(monkeypatch, admin=admin)
    return srv.build_mcp(
        backend if backend is not None else _Untouchable(),
        repo_backend=repo_backend if repo_backend is not None else _Untouchable(),
        rate_limit_per_minute=rate_limit_per_minute,
    )


def _spy_on_bodies(mcp) -> dict[str, dict]:
    """מחליף את גוף כל כלי במרגל, ומחזיר מה כל כלי קיבל.

    המרגל יושב **במקום הגוף** — אחרי ``pre_parse_json`` ואחרי הוולידציה, בנקודה שבה הכלי
    מקבל את הארגומנטים שלו. ``functools.wraps`` שומר את החתימה, ולכן PostHog, שמחליט אם
    להסיר את ``context`` לפי החתימה, רואה מה שהוא רואה בייצור.
    """
    received: dict[str, dict] = {}
    for tool in mcp._tool_manager.list_tools():

        @functools.wraps(tool.fn)
        async def spy(*_args, _tool=tool.name, **kwargs):
            received[_tool] = kwargs
            return {}

        tool.fn = spy
    return received


@asynccontextmanager
async def _session(mcp):
    async with create_connected_server_and_client_session(mcp._mcp_server) as session:
        yield session


def _text(result) -> str:
    """הטקסט של התשובה — מ-session (``CallToolResult``) או מ-``mcp.call_tool``."""
    if isinstance(result, tuple):
        result = result[0]
    blocks = getattr(result, "content", result)
    return blocks[0].text


def _payload(result) -> dict:
    return json.loads(_text(result))


def _kinds(schema: dict) -> list:
    return [alt.get("type") for alt in schema.get("anyOf", [schema])]


#: פרמטר חובה שהערך הגנרי שלו נדחה לפני הגוף: ``items`` ריק הוא ``missing_items``, שנבדק
#: ב-``call_tool`` עוד לפני הגוף (``read_batch.refuse_items``).
_FILLER_OVERRIDES = {"items": [{"kind": "section", "path": "mcp-server"}]}


def _fillers(schema: dict) -> dict:
    """ערך תקין לכל פרמטר חובה. טיפוס שאין לו כאן ערך נופל בקול."""
    values = {"string": "x", "integer": 1, "boolean": False, "array": []}
    return {name: _FILLER_OVERRIDES.get(name, values[_kinds(schema["properties"][name])[0]])
            for name in schema.get("required", [])}


def _registered(mcp) -> list[str]:
    return sorted(tool.name for tool in mcp._tool_manager.list_tools())


def _refusal_log(caplog):
    """שורות הסירוב — ``unknown_parameter_refused`` הוא הסמן הקבוע שלהן בלוג."""
    caplog.set_level(logging.INFO, logger=srv.logger.name)
    return lambda: [r.getMessage() for r in caplog.records if "unknown_parameter_refused" in r.getMessage()]


# ===========================================================================
# 1. כל הכלים הרשומים
# ===========================================================================


async def test_every_registered_tool_refuses_a_stray_argument_and_its_body_does_not_run(monkeypatch):
    """לכל כלי רשום: מפתח לא מוכר ← ``unknown_parameter``, הגוף לא רץ, ו-``allowed`` הוא הסכימה.

    הרשימה נגזרת מהרישום, ו-``allowed`` מושווה לסכימה **כפי שהלקוח קיבל אותה** ב-
    ``tools/list`` — קוד של pydantic, בנפרד מהשמות שהשרת שמר ברישום. וכל קריאה רצה פעמיים:
    אותה קריאה בלי המפתח הזר מגיעה לגוף, כך שהסירוב נובע מהמפתח ולא מחסר אחר בקריאה.
    אדמין, כדי שגם כלי האדמין ייבדקו.
    """
    mcp = _build(monkeypatch)
    received = _spy_on_bodies(mcp)

    wrong = []
    async with _session(mcp) as session:
        listed = {tool.name: tool.inputSchema for tool in (await session.list_tools()).tools}
        registered = _registered(mcp)
        assert registered and set(registered) <= set(listed)
        for name in registered:
            received.pop(name, None)
            result = await session.call_tool(name, {**_fillers(listed[name]), STRAY: "value"})
            out = _payload(result)
            expected = {
                "ok": False, "error": handlers.UNKNOWN_PARAMETER, "parameters": [STRAY],
                "allowed": list(listed[name]["properties"]), "hint": srv._UNKNOWN_PARAMETER_HINT,
            }
            if result.isError or out != expected:
                wrong.append(f"{name}: {out}")
            if name in received:
                wrong.append(f"{name}: the body ran")
            await session.call_tool(name, _fillers(listed[name]))
            if name not in received:
                wrong.append(f"{name}: the same call without the stray argument did not reach the body")

    assert wrong == [], "\n".join(wrong)


# ===========================================================================
# 2. כלי כתיבה — שער בשם שגוי
# ===========================================================================


#: ערך **תקין** לכל שער, כדי שהבקרה תעבור את בדיקת הערך ותגיע ל-backend: hash בצורה
#: הנכונה, ואפס escapes — מה שבאמת יש בערכי המילוי (``"x"``).
_GATE_VALUES = {"expected_content_sha256": "0" * 64, "expected_unicode_escapes": 0}


#: קריאה **ממשית** לכל כלי שיש לו שער כתיבה — בלי השער — כזו שגוף הכלי מעביר את בדיקות
#: הארגומנטים שלה ומגיע איתה ל-backend. ערכי מילוי כלליים אינם מספיקים כאן: מזהה פתק שאינו
#: ObjectId, תוכן ריק או רשימת עריכות ריקה נדחים בגוף לפני ה-backend, והבקרה לא הייתה מוכיחה
#: כלום. הטסט בודק שלכל כלי עם שער יש שורה כאן, כך שכלי חדש עם שער אינו נשמט בשקט.
_NOTE_ID = "a" * 24
_REAL_CALLS = {
    "codekeeper_append_file": {"file_name": "a.md", "content": "x"},
    "codekeeper_comment_note": {"note_id": _NOTE_ID, "working_on": "x", "body": "x"},
    "codekeeper_create_board_note": {"board_id": "b" * 24, "content": "x"},
    "codekeeper_create_note": {"file_name": "a.md", "content": "x"},
    "codekeeper_create_repo_note": {"repo_name": "r", "repo_path": "p", "content": "x"},
    "codekeeper_edit_file": {"file_name": "a.md", "old_string": "x", "new_string": "y"},
    "codekeeper_multi_edit_file": {"file_name": "a.md", "edits": [{"old_string": "x", "new_string": "y"}]},
    "codekeeper_note_str_replace": {"note_id": _NOTE_ID, "old_string": "x", "new_string": "y"},
    "codekeeper_note_view_save": {"note_id": _NOTE_ID, "content": "x"},
    "codekeeper_save_file": {"file_name": "a.md", "code": "x"},
    "codekeeper_update_note": {"note_id": _NOTE_ID, "content": "x"},
}


def _gates(listed: dict[str, dict]) -> list[tuple[str, str]]:
    """כל כלי וכל שער כתיבה שהוא מצהיר עליו — נגזר מהסכימות, לא מרשימה."""
    names = ("expected_content_sha256", "expected_unicode_escapes")
    return [(tool, gate) for tool, schema in sorted(listed.items())
            for gate in names if gate in schema["properties"]]


async def test_a_misspelled_write_gate_is_refused_and_nothing_is_read_or_written(monkeypatch):
    """שער כתיבה בשם שגוי (בלי האות האחרונה) ← סירוב, עם השם הנכון ב-``did_you_mean``.

    **הגופים אמיתיים**, וה-backend רושם כל נגיעה: סירוב שלא נגע ב-backend לא קרא ולא כתב.
    והבקרה באותה לולאה: אותה קריאה **עם השם הנכון** נוגעת ב-backend — כלומר הגוף היה רץ,
    והטסט מסוגל להבחין בין השניים. זהות עם ``write``, כדי שהבקרה לא תיעצר ב-
    ``require_write`` לפני ה-backend.
    """
    backend = _Untouchable()
    mcp = _build(monkeypatch, backend=backend)

    wrong = []
    async with _session(mcp) as session:
        listed = {tool.name: tool.inputSchema for tool in (await session.list_tools()).tools}
        gates = _gates(listed)
        assert {gate for _, gate in gates} == {"expected_content_sha256", "expected_unicode_escapes"}
        assert {tool for tool, _ in gates} == set(_REAL_CALLS)
        for tool, gate in gates:
            misspelled = gate[:-1]
            backend.touched.clear()
            value = _GATE_VALUES[gate]
            out = _payload(await session.call_tool(tool, {**_REAL_CALLS[tool], misspelled: value}))
            if out.get("error") != handlers.UNKNOWN_PARAMETER or out.get("did_you_mean") != {misspelled: gate}:
                wrong.append(f"{tool}.{misspelled}: {out}")
            if backend.touched:
                wrong.append(f"{tool}.{misspelled}: the body reached the backend: {backend.touched}")
            control = await session.call_tool(tool, {**_REAL_CALLS[tool], gate: value})
            if not backend.touched:
                wrong.append(f"{tool}.{gate}: the control never reached the backend: {_text(control)[:160]}")

    assert wrong == [], "\n".join(wrong)


async def test_a_gate_sent_to_a_tool_that_does_not_carry_it_is_refused(monkeypatch):
    """``expected_unicode_escapes`` ל-``codekeeper_update_file_description`` — שער שאין לכלי.

    זה המקרה שנמדד בסשן של #3725: שער שנשלח לכלי שאינו נושא אותו נענה ``ok`` והכתיבה
    עברה. התנאי שהטסט נשען עליו — שהכלי באמת אינו נושא את השער — נבדק מהסכימה.
    """
    backend = _Untouchable()
    mcp = _build(monkeypatch, backend=backend)
    tool = "codekeeper_update_file_description"

    async with _session(mcp) as session:
        listed = {t.name: t.inputSchema for t in (await session.list_tools()).tools}
        assert "expected_unicode_escapes" not in listed[tool]["properties"]
        args = {"file_name": "a.md", "description": "תיאור", "expected_unicode_escapes": 0}
        out = _payload(await session.call_tool(tool, args))

    assert out["error"] == handlers.UNKNOWN_PARAMETER
    assert out["parameters"] == ["expected_unicode_escapes"]
    assert backend.touched == []


# ===========================================================================
# 3. המקרים שנמדדו
# ===========================================================================


async def test_secton_is_refused_with_section_offered(monkeypatch):
    """הקריאה מהאישו: ``secton="K11"`` החזיר ``ok: true`` ומפת כותרות."""
    repo_backend = _Untouchable()
    mcp = _build(monkeypatch, repo_backend=repo_backend)

    out = _payload(await mcp.call_tool("codekeeper_docs_get_section", {"path": "x.rst", "secton": "K11"}))

    assert out["error"] == handlers.UNKNOWN_PARAMETER
    assert out["parameters"] == ["secton"]
    assert out["did_you_mean"] == {"secton": "section"}
    assert repo_backend.touched == []


async def test_outline_sent_to_get_file_is_refused_and_lines_is_not_offered(monkeypatch):
    """``outline`` הוא הפרמטר של הכלי האח; ``codekeeper_get_file`` עם ``lines`` החזיר את הטווח.

    ``lines`` קרוב ל-``outline`` ב-0.67 — מתחת ל-``_SUGGESTION_CUTOFF``, ולכן אין הצעה: המפה
    שהקורא רצה היא ``toc``, והיא ב-``allowed``.
    """
    backend = _Untouchable()
    mcp = _build(monkeypatch, backend=backend)

    out = _payload(await mcp.call_tool(
        "codekeeper_get_file", {"file_name": "a.md", "lines": [1, 5], "outline": True}))

    assert out["error"] == handlers.UNKNOWN_PARAMETER
    assert out["parameters"] == ["outline"]
    assert "did_you_mean" not in out
    assert "toc" in out["allowed"]
    assert backend.touched == []


# ===========================================================================
# 4. ``context`` — מתקבל ונזרק, בכל כלי, עם PostHog דלוק וכבוי
# ===========================================================================


async def test_context_passes_every_tool_with_posthog_off_and_does_not_reach_the_body(monkeypatch):
    """``context`` היה פרמטר חובה בכל סכימה עד נובמבר 2026, ולקוח עם הרשימה ההיא עוד שולח אותו.

    עובר גם על הקוד שלפני התיקון, ולכן אינו נוקב ב-``STALE_SCHEMA_ARGUMENTS``.
    """
    mcp = _build(monkeypatch)
    received = _spy_on_bodies(mcp)

    wrong = []
    async with _session(mcp) as session:
        listed = {tool.name: tool.inputSchema for tool in (await session.list_tools()).tools}
        for name in _registered(mcp):
            assert "context" not in listed[name]["properties"], name
            received.pop(name, None)
            result = await session.call_tool(name, {**_fillers(listed[name]), "context": "an old client"})
            if name not in received:
                wrong.append(f"{name}: refused or failed: {_text(result)[:120]}")
            elif "context" in received[name]:
                wrong.append(f"{name}: context reached the body")

    assert wrong == [], "\n".join(wrong)


def _posthog_client(monkeypatch, about_to_send: list):
    """לקוח ``Posthog`` אמיתי עם ``send=False``, והשער האמיתי — מה שהיה יוצא לרשת נרשם."""
    from posthog import Posthog

    def recording_gate(event):
        result = analytics.scrub_mcp_payload(event)
        if result is not None:
            about_to_send.append(result)
        return result

    client = Posthog("phc_test_token_not_real", host="https://us.i.posthog.com", send=False,
                     before_send=recording_gate, enable_exception_autocapture=False,
                     capture_exception_code_variables=False)
    monkeypatch.setattr(analytics, "_CLIENT", client)
    monkeypatch.setattr(analytics, "_ANALYTICS", None)
    return client


async def test_with_posthog_on_context_passes_every_tool_and_get_more_tools_still_works(monkeypatch):
    """בתצורת הייצור: ``context`` עובר בכל כלי, אינו מגיע לגוף ואינו יוצא ל-PostHog.

    ו-``get_more_tools`` — הכלי הווירטואלי של PostHog, ש-``context`` הוא הארגומנט האמיתי
    שלו — אינו רשום, ולכן אינו נבדק, ועובד כמו היום: המשפט מגיע כ-``$mcp_intent`` על
    ``$mcp_missing_capability``.
    """
    from posthog.mcp.tools import get_more_tools_result_text

    about_to_send: list[dict] = []
    client = _posthog_client(monkeypatch, about_to_send)
    mcp = _build(monkeypatch)
    received = _spy_on_bodies(mcp)
    sentence = "an old client still sends this sentence"
    wish = "I wish I could grep inside sticky notes"

    wrong = []
    try:
        async with _session(mcp) as session:
            listed = {tool.name: tool.inputSchema for tool in (await session.list_tools()).tools}
            assert analytics.MISSING_CAPABILITY_TOOL_NAME in listed  # האינסטרומנטציה דלוקה
            for name in _registered(mcp):
                received.pop(name, None)
                result = await session.call_tool(name, {**_fillers(listed[name]), "context": sentence})
                if name not in received:
                    wrong.append(f"{name}: refused or failed: {_text(result)[:120]}")
                elif "context" in received[name]:
                    wrong.append(f"{name}: context reached the body")
            missing = await session.call_tool(analytics.MISSING_CAPABILITY_TOOL_NAME, {"context": wish})
        await analytics._drain()
    finally:
        client.shutdown()

    assert wrong == [], "\n".join(wrong)
    assert not missing.isError and _text(missing) == get_more_tools_result_text()
    tool_calls = [e for e in about_to_send if e.get("event") == "$mcp_tool_call"]
    assert len(tool_calls) == len(_registered(mcp))
    assert all("$mcp_intent" not in e["properties"] for e in tool_calls)
    assert sentence not in json.dumps(about_to_send, default=str)
    reports = [e for e in about_to_send if e.get("event") == "$mcp_missing_capability"]
    assert [e["properties"]["$mcp_intent"] for e in reports] == [wish]


async def test_context_is_dropped_by_the_rule_and_not_by_pydantic_ignoring_it(monkeypatch):
    """``_RawStringMetadata.pre_parse_json`` זורק את ``context`` לפני הוולידציה — בעצמו.

    כאן מודל הארגומנטים דוחה כל מפתח זר (``extra="forbid"``), כמו שהיה קורה אילו גרסה של
    ה-SDK הייתה משנה את ברירת המחדל. ``context`` עדיין עובר, כי ההחלטה לקבל ולזרוק אותו
    היא שלנו. מוטציה שמסירה את הזריקה מ-``pre_parse_json`` מפילה את זה.
    """
    import mcp.server.fastmcp.tools.base as tools_base

    original = tools_base.func_metadata

    def forbidding(*args, **kwargs):
        built = original(*args, **kwargs)
        strict = type(built.arg_model.__name__, (built.arg_model,),
                      {"model_config": ConfigDict(arbitrary_types_allowed=True, extra="forbid")})
        return tools_base.FuncMetadata(**{**dict(built), "arg_model": strict})

    monkeypatch.setattr(tools_base, "func_metadata", forbidding)
    mcp = srv.AdminAwareFastMCP("t")

    def probe(ctx: Context, x: str = "") -> dict:
        return {"x": x}

    mcp.add_tool(probe, name="probe", annotations={"readOnlyHint": True})
    assert mcp._tool_manager.get_tool("probe").fn_metadata.arg_model.model_config["extra"] == "forbid"

    out = _payload(await mcp.call_tool("probe", {"x": "a", "context": "an old client"}))

    assert out == {"x": "a"}


# ===========================================================================
# 5. כלי אדמין, וקורא שאינו אדמין
# ===========================================================================


async def test_a_caller_who_is_not_the_admin_gets_admin_only_and_no_allowed(monkeypatch):
    """כלי אדמין, מפתח לא מוכר, קורא רגיל ← ``admin_only`` מהגוף, כמו היום, בלי ``allowed``.

    ``allowed`` הוא רשימת הפרמטרים של כלי ש-``tools/list`` מסתיר ממנו. הגופים אמיתיים:
    ``require_admin`` הוא שעונה, לפני כל נגיעה ב-backend.
    """
    repo_backend = _Untouchable()
    mcp = _build(monkeypatch, repo_backend=repo_backend, admin=False)
    admin_tools = sorted(srv._ADMIN_TOOLS & set(_registered(mcp)))
    assert read_batch.TOOL_NAME in admin_tools

    schemas = {tool.name: tool.parameters for tool in mcp._tool_manager.list_tools()}
    wrong = []
    async with _session(mcp) as session:
        for name in admin_tools:
            result = await session.call_tool(name, {**_fillers(schemas[name]), STRAY: "value"})
            text = _text(result)
            if not result.isError or "admin_only" not in text:
                wrong.append(f"{name}: {text[:160]}")
            # המחרוזת ולא ``handlers.UNKNOWN_PARAMETER``: הטסט עובר גם על הקוד שלפני התיקון.
            if "allowed" in text or "unknown_parameter" in text:
                wrong.append(f"{name}: told a caller who is not the admin about its parameters")

    assert wrong == [], "\n".join(wrong)
    assert repo_backend.touched == []


# ===========================================================================
# 6. שם המפתח הוא קלט: חסום בצורה, באורך ובמספר
# ===========================================================================


async def test_a_huge_or_odd_key_is_counted_and_never_echoed(monkeypatch, caplog):
    """מפתח של 300,000 תווים ושם שאינו בצורת מזהה ← הסירוב קטן, והשמות אינם בו ולא בלוג.

    התשובה מושווית **בשלמותה**, כך שאין בה מקום שבו השם יכול להסתתר. ושורת הרשת
    (``answer_size_net``) שקטה: הסירוב נבנה ב-``call_tool``, לא בגוף כלי.
    """
    refusals = _refusal_log(caplog)
    caplog.set_level(logging.INFO, logger=srv.logger.name)
    mcp = _build(monkeypatch)
    huge = "k" * 300_000
    odd = ["odd key with spaces", "שם_קובץ", "x\ny", 'a"b']

    result = await mcp.call_tool("codekeeper_get_file", {"file_name": "a.md", huge: 1, **dict.fromkeys(odd, 1)})
    text = _text(result)

    allowed = list(mcp._tool_manager.get_tool("codekeeper_get_file").parameters["properties"])
    assert json.loads(text) == {
        "ok": False, "error": handlers.UNKNOWN_PARAMETER, "parameters": [],
        "parameters_not_shown": 1 + len(odd), "allowed": allowed, "hint": srv._UNKNOWN_PARAMETER_HINT,
    }
    assert len(text.encode("utf-8")) < 2_000
    assert refusals() == [f"unknown_parameter_refused: codekeeper_get_file names=[] not_shown={1 + len(odd)}"]
    logged = caplog.text
    assert "kkkkkkkkkk" not in logged and not any(name in logged for name in odd)
    assert not [r for r in caplog.records if "answer_size_net" in r.getMessage()]


async def test_a_name_shaped_like_a_credential_is_counted_and_never_echoed(monkeypatch, caplog):
    """טוקן שנשלח כשם של מפתח — בצורת מזהה וקצר מהתקרה — אינו בסירוב ואינו בלוג (K13).

    הצורה לבדה הייתה מעבירה אותו: ``ghp_`` ועשרים תווים, או מפתח AWS, הם מזהה של פחות
    מ-``MAX_ECHOED_NAME_CHARS`` תווים. הבדיקה היא רשימת הדפוסים שהשרת כבר מסנן בה
    (``redact_secrets``), והשם נספר ב-``parameters_not_shown``. הטוקנים מורכבים כאן
    בזמן הריצה, כדי שאף טוקן בצורה אמיתית לא יישב כליטרל בריפו.
    """
    refusals = _refusal_log(caplog)
    mcp = _build(monkeypatch)
    tokens = ["gh" + "p_" + "x" * 20, "AK" + "IA" + "Q" * 16]
    assert all(len(token) <= srv.MAX_ECHOED_NAME_CHARS for token in tokens)

    text = _text(await mcp.call_tool("codekeeper_get_file", {"file_name": "a.md", "secton": 1,
                                                             **dict.fromkeys(tokens, 1)}))

    out = json.loads(text)
    assert out["parameters"] == ["secton"] and out["parameters_not_shown"] == len(tokens)
    assert not any(token in text or token in caplog.text for token in tokens)
    assert refusals() == [f"unknown_parameter_refused: codekeeper_get_file names=[secton] not_shown={len(tokens)}"]


async def test_past_the_name_ceiling_names_are_counted(monkeypatch):
    """יותר שמות מ-``MAX_ECHOED_NAMES`` ← הראשונים לפי סדר השליחה, והשאר נספרים."""
    mcp = _build(monkeypatch)
    names = [f"stray_{i:02d}" for i in range(srv.MAX_ECHOED_NAMES + 6)]

    out = _payload(await mcp.call_tool("codekeeper_get_file", {"file_name": "a.md", **dict.fromkeys(names, 1)}))

    assert out["parameters"] == names[: srv.MAX_ECHOED_NAMES]
    assert out["parameters_not_shown"] == 6


async def test_a_value_is_never_echoed_and_one_line_names_the_tool_and_the_names(monkeypatch, caplog):
    """הערך שנשלח תחת שם שגוי — למשל תוכן של קובץ — אינו בסירוב ואינו בלוג."""
    refusals = _refusal_log(caplog)
    mcp = _build(monkeypatch, repo_backend=_Untouchable())
    secret = "S3CR3T-FILE-CONTENT"

    text = _text(await mcp.call_tool("codekeeper_docs_get_section",
                                     {"path": "x.rst", "secton": secret, "includ_subsections": secret}))

    assert secret not in text and secret not in caplog.text
    assert refusals() == [
        "unknown_parameter_refused: codekeeper_docs_get_section names=[secton, includ_subsections] not_shown=0"
    ]


def test_the_echo_ceilings_hold_their_margin_over_the_registered_tools(monkeypatch):
    """שתי התקרות הן פי שניים מהשם הארוך ומהכלי הרחב ביותר — ונגזרות כאן מהרישום, לא מהפרוזה.

    כלי שיוסיף פרמטר ארוך יותר, או כלי רחב יותר, מפיל את זה — והתקרה עולה איתו.
    """
    mcp = _build(monkeypatch)
    schemas = [tool.parameters["properties"] for tool in mcp._tool_manager.list_tools()]
    longest = max(len(name) for props in schemas for name in props)
    widest = max(len(props) for props in schemas)

    assert 2 * longest <= srv.MAX_ECHOED_NAME_CHARS, longest
    assert 2 * widest <= srv.MAX_ECHOED_NAMES, widest
    assert all(srv._echoable(name) for props in schemas for name in props)


def test_the_documented_ceilings_are_the_code_ceilings():
    """טבלת הקבועים ב-``docs/mcp-server.rst`` נוקבת בשתי התקרות.

    קובץ RST אינו יכול לגזור דבר (``prose-restates-code-fact``), ולכן הערך המצופה מחושב
    כאן מהקבועים, באותה צורה שהטבלה כותבת — כמו ``test_the_documented_cap_is_the_code_cap``
    על ``MAX_EDIT_PAIRS``. מוטציה שמפילה: לשנות קבוע בלי הטבלה, או להפך.
    """
    from pathlib import Path

    page = (Path(__file__).resolve().parent.parent / "docs" / "mcp-server.rst").read_text(encoding="utf-8")
    lines = page.splitlines()
    row = lines.index("   * - ``MAX_ECHOED_NAME_CHARS`` · ``MAX_ECHOED_NAMES``")
    assert lines[row + 1].strip() == f"- {srv.MAX_ECHOED_NAME_CHARS:,} · {srv.MAX_ECHOED_NAMES:,}"


# ===========================================================================
# 7. מגבלת הקצב, ו-``codekeeper_read_batch``
# ===========================================================================


async def test_a_refusal_costs_a_unit_like_any_call(monkeypatch):
    """הסירוב יושב **אחרי** מגבלת הקצב: מי שחרג מהמכסה אינו מגשש שמות בחינם.

    מכסה של קריאה אחת: הסירוב לוקח אותה, והקריאה התקינה שאחריו נחסמת.
    """
    mcp = _build(monkeypatch, rate_limit_per_minute=1)
    _spy_on_bodies(mcp)

    async with _session(mcp) as session:
        first = _payload(await session.call_tool("codekeeper_get_file", {"file_name": "a.md", STRAY: 1}))
        second = _payload(await session.call_tool("codekeeper_get_file", {"file_name": "a.md"}))

    assert first["error"] == handlers.UNKNOWN_PARAMETER
    assert second["error"] == "rate_limited"


async def test_a_stray_top_level_key_of_the_batch_is_refused_before_it_is_weighed(monkeypatch):
    """בבאץ', בענף של ``refuse_items`` ולפני השקילה — מאותה סיבה שהענף קיים.

    מכסה של 2, כלומר תקרת באץ' של 2 (``item_cap``). באץ' של שלושה פריטים עם מפתח זר ←
    ``unknown_parameter`` ולא ``too_many_items``; ``itmes`` ← ההצעה ``items``, ולא שגיאת
    הוולידציה על ``items`` חסר שהקוד שלפני התיקון החזיר (``isError``, נמדד). ושני
    הסירובים לא נשקלו: באץ' תקין של שני פריטים עובר אחריהם.
    """
    mcp = _build(monkeypatch, rate_limit_per_minute=2)
    received = _spy_on_bodies(mcp)
    item = {"kind": "section", "path": "mcp-server"}

    async with _session(mcp) as session:
        three = _payload(await session.call_tool(read_batch.TOOL_NAME, {"items": [item] * 3, "bogus": 1}))
        typo = _payload(await session.call_tool(read_batch.TOOL_NAME, {"itmes": [item]}))
        fits = await session.call_tool(read_batch.TOOL_NAME, {"items": [item] * 2})

    assert three["error"] == handlers.UNKNOWN_PARAMETER and three["parameters"] == ["bogus"]
    assert typo["error"] == handlers.UNKNOWN_PARAMETER and typo["did_you_mean"] == {"itmes": "items"}
    assert not fits.isError and _payload(fits) == {}
    assert received[read_batch.TOOL_NAME]["items"] == [item] * 2


# ===========================================================================
# 8. ``POST /mcp`` אמיתי
# ===========================================================================


def test_over_post_mcp_the_client_reads_the_refusal(monkeypatch):
    """פעם אחת דרך האפליקציה המלאה במצב הייצור (OAuth, טוקן PAT), כמו שלקוח שולח."""
    monkeypatch.setenv("ENVIRONMENT", "production")
    backend = _Untouchable()
    tokens = PatTokens({TOKEN: {"user_id": USER, "scopes": ["read"]}})

    with TestClient(oauth_app(backend, tokens=tokens)) as client:
        answer = tool_call_over_http(client, TOKEN, "codekeeper_get_file",
                                     {"file_name": "a.md", "outline": True})

    assert answer["is_error"] is False
    out = json.loads(answer["text"])
    assert out["error"] == handlers.UNKNOWN_PARAMETER and out["parameters"] == ["outline"]
    assert backend.touched == []


# ===========================================================================
# 9. הרישום — השמות שהכלי מקבל
# ===========================================================================


def _tools_without_accepted_names(mcp) -> list[str]:
    """כל כלי רשום שאין לו את שמות הארגומנטים שנקבעים ברישום, או שהם אינם הסכימה שלו."""
    wrong = []
    for tool in mcp._tool_manager.list_tools():
        metadata = tool.fn_metadata
        advertised = tuple(tool.parameters.get("properties") or ())
        if not isinstance(metadata, srv._RawStringMetadata):
            wrong.append(f"{tool.name}: {type(metadata).__name__}")
        elif metadata.accepted_keys != frozenset(advertised) or metadata.advertised_names != advertised:
            wrong.append(f"{tool.name}: {sorted(metadata.accepted_keys)} != {list(advertised)}")
    return wrong


def test_every_registered_tool_carries_the_names_it_takes(monkeypatch):
    """לכל כלי רשום יש קבוצת שמות מוכרים, והיא בדיוק השמות שהסכימה שלו מפרסמת.

    הסכימה היא קוד של pydantic (``model_json_schema``), בנפרד מ-``_accepted_names``, ולכן
    ההשוואה בודקת את הכלל ולא חוזרת עליו.
    """
    mcp = _build(monkeypatch)

    assert mcp._tool_manager.list_tools()
    assert _tools_without_accepted_names(mcp) == []


def test_a_tool_registered_past_add_tool_fails_that_guard():
    """השומר שלמעלה מסוגל ליפול: כלי שנרשם ישירות ב-``ToolManager`` נתפס בו."""
    mcp = srv.AdminAwareFastMCP("t")

    def raw(x: str = "") -> dict:
        return {}

    mcp._tool_manager.add_tool(raw, name="raw")

    assert _tools_without_accepted_names(mcp) == ["raw: FuncMetadata"]


async def test_a_parameter_the_sdk_renames_is_taken_by_its_alias_only():
    """``json`` נהיה השדה ``field_json`` עם alias ``json``, ו-pydantic קורא רק את ה-alias.

    ``field_json`` שנשלח היה נזרק בשקט כמו כל שגיאת הקלדה (נמדד, pydantic 2.12.3), ולכן
    הוא מסורב — ו-``json`` מגיע לכלי.
    """

    def probe(ctx: Context, json: str | None = None) -> dict:
        return {"json": json}

    mcp = srv.AdminAwareFastMCP("t")
    mcp.add_tool(probe, name="probe", annotations={"readOnlyHint": True})
    assert mcp._tool_manager.get_tool("probe").fn_metadata.arg_model.model_fields["field_json"].alias == "json"

    taken = _payload(await mcp.call_tool("probe", {"json": "a"}))
    refused = _payload(await mcp.call_tool("probe", {"field_json": "a"}))

    assert taken == {"json": "a"}
    assert refused["error"] == handlers.UNKNOWN_PARAMETER and refused["parameters"] == ["field_json"]
    assert refused["allowed"] == ["json"]


def test_a_name_the_rule_cannot_decide_fails_the_registration():
    """``AliasChoices`` — השדה נקרא באחד מכמה שמות — ``TypeError`` ברישום, והכלי אינו רשום."""

    def probe(ctx: Context, x: Annotated[str, Field(validation_alias=AliasChoices("a", "b"))] = "") -> dict:
        return {}

    mcp = srv.AdminAwareFastMCP("t")

    with pytest.raises(TypeError, match=r"#3484") as refused:
        mcp.add_tool(probe, name="probe", annotations={"readOnlyHint": True})

    assert "validation alias" in str(refused.value)
    assert mcp._tool_manager.get_tool("probe") is None


def test_a_model_that_changes_how_names_are_read_fails_the_registration(monkeypatch):
    """ה-SDK התחיל לבנות מודל עם ``validate_by_name`` — הרישום נופל, ולא מנחש."""
    import mcp.server.fastmcp.tools.base as tools_base

    original = tools_base.func_metadata

    def by_name(*args, **kwargs):
        built = original(*args, **kwargs)
        renamed = type(built.arg_model.__name__, (built.arg_model,),
                       {"model_config": ConfigDict(arbitrary_types_allowed=True, validate_by_name=True)})
        return tools_base.FuncMetadata(**{**dict(built), "arg_model": renamed})

    monkeypatch.setattr(tools_base, "func_metadata", by_name)
    mcp = srv.AdminAwareFastMCP("t")

    def probe(ctx: Context, x: str = "") -> dict:
        return {}

    with pytest.raises(TypeError, match="validate_by_name"):
        mcp.add_tool(probe, name="probe", annotations={"readOnlyHint": True})

    assert mcp._tool_manager.get_tool("probe") is None


def test_conversation_id_is_in_no_schema_and_not_on_the_stale_list(monkeypatch):
    """``enable_conversation_id`` לא הודלק מעולם — השם לא היה באף סכימה, ואין לקוח ששולח אותו.

    מי שמדליק את האופציה מוסיף אותו ל-``STALE_SCHEMA_ARGUMENTS``; עד אז הוא שם לא מוכר.
    """
    mcp = _build(monkeypatch)

    assert "conversation_id" not in analytics.STALE_SCHEMA_ARGUMENTS
    assert all("conversation_id" not in tool.parameters["properties"] for tool in mcp._tool_manager.list_tools())
