"""PostHog MCP analytics for the CodeKeeper MCP server.

``posthog.mcp.instrument(server, client)`` auto-captures a ``$mcp_*`` event for
every tool call, tool listing and handshake. The instrumentation itself is one
line; everything else in this module is the **privacy gate** around it.

Why a gate is needed here specifically: on this server the tool arguments and
the tool results *are* the user's content. ``codekeeper_get_file`` returns a
file body, ``codekeeper_save_file`` receives one, and sticky notes and mirrored
documents run through the same tools. The SDK's own sanitizer redacts sensitive
**keys** by name and binary blobs — it does not, and does not claim to, keep
file content out of an event.

The gate has three layers:

1. ``enable_conversation_id`` and ``context`` stay off — ``context`` is passed
   as ``False`` explicitly, because the SDK's default is ``True``; why it is off
   is in :func:`instrument_mcp_server`. ``report_missing`` is on: it adds one
   virtual ``get_more_tools`` tool the agent calls to say which capability it
   wishes existed, and it changes none of the existing tools.
2. ``before_send`` on the ``Posthog`` client keeps an **allowlist** of
   ``$mcp_*`` properties. Deleting the known payload keys would be a blocklist,
   and the MCP SDK is pre-1.0: a payload property added in a future release
   would ship before anyone thought to extend the list. An allowlist drops the
   unknown key instead of forwarding it. Two of the allowlisted properties are
   agent- or library-written free text rather than server metadata, so they sit
   in their own set and are admitted **only when the value is a string** — a
   dict or a list under the same name is a whole structure, and it travels
   whole.
3. Every ``$exception_list[*].value`` is replaced, on **every** event. Two
   separate routes end there. The sibling event that rides along with a failed
   tool call carries the *full* exception chain, while ``$mcp_error_message``
   carries only the primary entry the SDK already truncated to 2,048
   characters. And ``enable_exception_autocapture`` hooks ``sys.excepthook`` /
   ``threading.excepthook``, so an uncaught exception anywhere in the process —
   the repo-autosync daemon, a pymongo error naming a file — arrives as a plain
   ``$exception`` with no ``$mcp_*`` key to key off. This client serves only
   this server, so the rule is unconditional.

**What still never leaves, and what now does.** ``$mcp_parameters`` (on a write
tool, the file itself) and ``$mcp_response`` (file bodies, sticky notes,
mirrored documents) are blocked on every event, with no exception and no
discriminator that can open them. What *is* forwarded is two free-text fields
whose exposure was accepted deliberately by the project owner, not derived:

* ``$mcp_intent`` — the sentence the agent writes when it calls
  ``get_more_tools`` to say which capability it is missing; with ``context``
  off, that call is the only thing that produces the property. Agent-authored
  and unfiltered except for the secret patterns below: the SDK's parameter
  description asks for "a description of your goal", and nothing stops the
  agent from putting more in it.
* ``$mcp_error_message`` — the failed call's primary exception message, for
  **every** error type rather than only ``ValidationError`` as before. Measured
  costs, so nobody has to rediscover them: Pydantic renders the rejected
  ``input_value`` into a validation message and keeps its head *and* its tail
  around a 50-character cap, so a secret at either end of the input travels
  whole; on a missing required field it reports the entire arguments object.
  Beyond Pydantic, a library exception that escapes a tool arrives here too —
  a pymongo failure can name the queried title, an OS error can name a path.
  The tool bodies in ``repo_backend.py`` catch broadly and return
  ``{"ok": False, "error": ...}`` rather than raising, which is what keeps this
  narrow in practice; that is a property of today's code, not a guarantee of
  the gate.

Both of those strings are then run through
:func:`mcp_server.redaction.redact_secrets` — the **same** pattern list that
filters the agent primer, imported rather than re-implemented. Inventing a
second sanitizer for free text is what fails silently (see
``amir-bug-patterns``, ``secret-in-derived-text``): when each sink kept its own
list, a pattern was added to one and forgotten in the other.

**What that filter buys, measured — and what it does not.** Every known secret
*shape* is caught anywhere in the string, mid-message included: an AWS key in
the tail of a Pydantic ``input_value``, ``ghp_``, ``ckmcp_``, ``sk-``, a JWT, a
``Bearer`` header, a ``scheme://user:pass@host`` connection string. What it
does **not** catch is the name-based rule (``API_KEY=…``) when the assignment
sits mid-line, because that rule is anchored to the start of a line — and a
Pydantic message is one long line. That anchor protects the primer from having
``key=value`` deleted out of prose. So this is a real reduction in exposure and
**not** a guarantee: the fields above are still free text, and the paragraph
about what they can carry still stands.

A missing or broken PostHog configuration never takes the server down: in
production analytics simply does not run, and only a development/debug
environment fails loudly.
"""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import logging
import os
from typing import Any, Optional

from pydantic import TypeAdapter, ValidationError

from .handlers import FILE_READ_MODES, ReadMode
from .redaction import redact_secrets

logger = logging.getLogger(__name__)

ENV_PROJECT_TOKEN = "POSTHOG_PROJECT_TOKEN"
ENV_HOST = "POSTHOG_HOST"

# Verbatim from the PostHog framework rules: a missing key must never be a
# silent no-op in development, because "no events" and "analytics disabled"
# look identical from the outside.
_MISSING_CONFIG_TEMPLATE = (
    "{var} variable required by PostHog is missing or un-configured, this causes "
    "events to be silently missed. This error stops appearing once {var} is configured"
)

# ``$mcp_*`` properties allowed onto the wire. Every name here was read off
# ``posthog.mcp.constants.PostHogMCPAnalyticsProperty`` and is server- or
# protocol-side metadata: a name, a version, a duration, a boolean or an id.
# Anything else carrying the ``$mcp_`` prefix is dropped — including a property
# a future SDK release adds that nobody here has seen yet.
_ALLOWED_MCP_PROPERTIES = frozenset(
    {
        "$mcp_source",
        "$mcp_client_name",
        "$mcp_client_version",
        "$mcp_client_user_agent",
        "$mcp_vendor_client",
        "$mcp_protocol_version",
        "$mcp_conversation_id",
        "$mcp_duration_ms",
        "$mcp_is_error",
        "$mcp_error_type",
        "$mcp_listed_tool_names",
        "$mcp_resource_name",
        "$mcp_server_name",
        "$mcp_server_version",
        "$mcp_tool_category",
        "$mcp_tool_description",
        "$mcp_tool_name",
    }
)

#: ``$mcp_intent_source`` — מאיפה הגיעה הכוונה, לא מה היא אמרה.
#:
#: תווית סגורה שה-SDK כותב בעצמו, ולכן היא נאכפת מול הערכים שלו ולא מתקבלת
#: כמחרוזת חופשית. הערכים נקראו מ-``posthog.mcp._intent``:
#: ``context_parameter`` כשהמשפט הגיע מארגומנט ``context`` — היום רק זה של
#: ``get_more_tools`` (``record_missing_capability`` ב-
#: ``posthog/mcp/_instrumentation.py``), כי האופציה ``context`` כבויה; ו-
#: ``inferred`` כש-``intent_fallback`` גזר אותה (כבוי כאן, ונשמר כדי שהדלקתו
#: לא תשתיק את השדה).
#:
#: **למה לא ברשימת המטא-דאטה הרגילה.** שם כל ערך עובר בלי בדיקת טיפוס, וזה
#: נכון לשדות שה-SDK מייצר כמספר או כבוליאני. כאן השדה אמור להיות אחת משתי
#: מילים, ומבנה שיגיע תחתיו במהדורה עתידית היה עובר שלם — אותו חור בדיוק
#: שכבר נמדד ב-``$mcp_error_message``, רק בשם אחר.
_ALLOWED_INTENT_SOURCES = frozenset({"context_parameter", "inferred"})

#: Allowed like the set above, **but only when the value is a string** — and the
#: string is run through :func:`~mcp_server.redaction.redact_secrets` first.
#:
#: These two are the free text the gate forwards on purpose: the sentence an
#: agent wrote, and the message a failed call raised. The type check is not
#: decoration. It was measured: a dict sent under ``$mcp_error_message`` — and
#: the same under ``$mcp_intent`` — passed an earlier version of this gate with
#: a file body nested inside it. "A sentence a human reads" is the whole
#: justification for admitting them, and a dict or a list is not that sentence;
#: it is a structure, and a structure travels whole.
#:
#: They are kept in their own set rather than folded into
#: ``_ALLOWED_MCP_PROPERTIES`` so neither the string rule nor the redaction can
#: be lost by someone moving a name between lines. What the two of them cost is
#: written out in the module docstring, in measurements rather than adjectives.
_ALLOWED_FREE_TEXT_PROPERTIES = frozenset(
    {
        "$mcp_error_message",
        "$mcp_intent",
    }
)

# Blocked on every event, with no discriminator anywhere in this module that can
# open them. Named here so the reason is on the record rather than inferred from
# an absence:
#   $mcp_parameters  the tool arguments — on save/edit/append they *are* the file
#   $mcp_response    the tool result — file bodies, sticky notes, documents
# The list is documentation. The two allowlists above are what actually decide,
# and a test keeps this set disjoint from both of them.
_PAYLOAD_PROPERTIES = frozenset(
    {
        "$mcp_parameters",
        "$mcp_response",
    }
)

# ---------------------------------------------------------------------------
# מאפיין משלנו: באיזה **מצב קריאה** רצה קריאת קובץ
# ---------------------------------------------------------------------------
#
# ``outline=true`` ו-``lines=[5, 80]`` הן אותו כלי, ולכן הדשבורד סופר אותן
# באותה עמודה — בזמן שהן הפוכות במשמעות: אאוטליין הוא מפה זולה, וקריאת תוכן
# היא הניווט היקר שהמפה באה להחליף. עמודה שסופרת את שתיהן יחד לא יכולה להראות
# שהאחת החליפה את השנייה, וזה בדיוק המדד שהעמוד נבנה כדי למדוד.
#
# **למה מאפיין נגזר ולא הפרמטרים עצמם.** ההבחנה חיה ב-``$mcp_parameters``,
# והוא חסום — ונשאר חסום, כי בכלי הכתיבה הוא הקובץ עצמו. לכן במקום לפתוח את
# הארגומנטים, השרת מחשב בעצמו **תווית אחת מתוך קבוצה סגורה** ושולח אותה. מה
# שיוצא הוא המילה ``outline``, ``section``, ``query``, ``range`` או ``full`` —
# לעולם לא ערך שהגיע מהקורא. הנגזרת נשענת על **נוכחות** הפרמטר, לא על תוכנו.
#
# **מה סופר את התווית היום, ומה לא.** נקודת הקצה של הדשבורד,
# ``ck_mcp_navigation_cost_v2``, סופרת ``outline_reads`` ו-``content_reads``
# **רק** על ``codekeeper_get_repo_file`` (``countIf`` על שם הכלי — נקרא מהגדרת
# נקודת הקצה ב-PostHog). כלומר התוויות של ``codekeeper_get_file`` אינן נכנסות
# לאף עמודה בדשבורד, וגם לא "מנפחות" אותה. הן קיימות כדי שהאירוע עצמו יגיד את
# האמת: בלעדיהן קריאה שהחזירה מפה או מופעים הייתה מסומנת ``full``, וכל שאילתה
# על ``ck_read_mode`` — בדשבורד שייבנה מחר או ישירות מול האירועים — הייתה קוראת
# קובץ מלא במקום שלא נקרא.
CK_READ_MODE_KEY = "ck_read_mode"
#: מפה במקום תוכן: ``outline=true`` של ``codekeeper_get_repo_file``, ו-``toc=true``
#: של ``codekeeper_get_file``. **ערך אחד לשניהם ולא ``toc`` משלו**, כי זו אותה
#: קריאה במשמעות — רשימת כותרות או סמלים עם טווחי שורות, בלי תוכן — ועמודה
#: שסופרת מפות צריכה לספור את שתיהן. הכלי עצמו נמצא ממילא ב-``$mcp_tool_name``.
READ_MODE_OUTLINE = "outline"
#: ``codekeeper_get_file`` עם ``section`` — סעיף אחד במקום הקובץ. תווית משלו,
#: ולא ``range`` ולא ``full``: הקורא לא נקב בטווח ולא ביקש את הקובץ, אלא בכותרת,
#: וזו השאלה שהעמודה נבנתה כדי לענות עליה — איך הסוכן ניווט.
READ_MODE_SECTION = "section"
#: ``codekeeper_get_file`` עם ``query`` — מופעים במקום תוכן. תווית משלו ולא
#: ``full``: זו קריאה **זולה** באותה משפחה של ``outline``, ובלי הערך הזה כל
#: קריאה כזו הייתה מסומנת כקריאת קובץ מלא — ראו למעלה מה זה משנה ומה לא.
READ_MODE_QUERY = "query"
READ_MODE_RANGE = "range"
READ_MODE_FULL = "full"

#: הקבוצה הסגורה שהשער אוכף. מאפיין משלנו אינו נושא את התחילית ``$mcp_``
#: ולכן רשימת ההיתר שלמעלה אינה חלה עליו — בלי האכיפה הזו היה כאן שם שדרכו
#: אפשר לשלוח כל מחרוזת, כלומר בדיוק החור שהשער קיים כדי לסגור. באג בקולבק
#: שיחזיר משהו אחר מפיל את הערך, לא מעביר אותו.
_ALLOWED_CUSTOM_PROPERTIES: dict[str, frozenset[str]] = {
    CK_READ_MODE_KEY: frozenset(
        {READ_MODE_OUTLINE, READ_MODE_SECTION, READ_MODE_QUERY, READ_MODE_RANGE, READ_MODE_FULL}
    ),
}

#: שני הכלים שמקבלים ``lines``, ורק הם.
#:
#: **הרשימה משוכפלת כאן ולא מיובאת מ-``server.py``, וזו הגבלה אמיתית ולא
#: העדפה:** ``server.py`` מייבא את המודול הזה, וייבוא הפוך היה מעגלי. שמות
#: הכלים עצמם הם מחרוזות בתוך המעטרים ``@mcp.tool(name=...)``, ולהוציא אותם
#: למודול קבועים פירושו לגעת בכל הרשמות הכלים — שינוי רחב בהרבה ממה שהמדד
#: הזה מצדיק, ובמשטח שטעות הקלדה בו שוברת כלי בפרודקשן.
#:
#: **מה שסוגר את הפער הוא אכיפה, לא זיכרון:**
#: ``test_the_file_read_tool_names_still_match_the_registered_tools`` בונה שרת
#: אמיתי, שואל אילו כלים מצהירים על ``lines`` בסכימה שלהם, ומשווה לקבוצה כאן.
#: הוא נגזר ממקור האמת ולא מרשימה שנייה קשיחה, ולכן שינוי שם כלי מפיל אותו
#: ברעש. בלעדיו הכשל היה שקט לגמרי: הטבלה ב-``/admin/mcp`` הייתה ממשיכה
#: להיטען, פשוט עם אפסים בשתי העמודות החדשות.
#:
#: אותה מוסכמה שכבר קיימת בין ``outline.py`` ל-``backend.py``.

#: **איזה פרמטר קריאה שייך לאיזה כלי, ובאיזה סדר התווית נבחרת.** השאלה אינה "מה
#: נשלח" אלא "מה הכלי הזה בכלל מקבל". ``outline`` קיים רק ב-``codekeeper_get_repo_file``,
#: ו-``toc``, ``section`` ו-``query`` רק ב-``codekeeper_get_file``. **מפתח תועה של הכלי
#: האחר כבר אינו מגיע לכאן מכלי רשום** (#3484): ``AdminAwareFastMCP.call_tool`` מסרב לקריאה
#: כזו (``unknown_parameter``) מעל העטיפה של PostHog, ולכן היא אינה נלכדת בכלל. עד אז
#: הקולבק קיבל את המילון הגולמי, לפני ש-pydantic סילק ממנו את המפתח, וקריאה כזו הייתה
#: נספרת בעמודה הלא נכונה בלי השיוך הזה. **השיוך נשאר**, כי הוא קובע את הסדר (למטה), וכי
#: קריאה שה-``call_tool`` הזה אינו בודק — כלי שנרשם בלי ``add_tool``, או כלי אדמין שנקרא
#: בידי מי שאינו אדמין — עוד מגיעה לכאן כמו שנשלחה.
#:
#: **והסדר של ``codekeeper_get_file`` אינו כתוב כאן — הוא ``FILE_READ_MODES`` של
#: ``handlers``**, אותו מבנה שממנו הכלי גוזר את הזוגות שהוא דוחה (#3472, SUGG-005).
#: כך קריאה שנדחתה כזוג מתויגת לפי המצב הראשון בקוד הסירוב שלה, בלי ששני מקומות
#: צריכים לזכור אותו סדר. לכלי הריפו יש זוג אחד, ``outline_and_lines``
#: (``RepoBackend.get_file``), והסדר שלו — ``outline`` ואז ``lines`` — כתוב כאן.
_TOOL_READ_MODES: dict[str, tuple[ReadMode, ...]] = {
    "codekeeper_get_file": FILE_READ_MODES,
    "codekeeper_get_repo_file": (ReadMode("outline", flag=True), ReadMode("lines", flag=False)),
}

#: התווית של כל פרמטר קריאה. ``toc`` ו-``outline`` שניהם ``outline`` — ראו
#: :data:`READ_MODE_OUTLINE`.
_READ_MODE_LABELS: dict[str, str] = {
    "outline": READ_MODE_OUTLINE,
    "toc": READ_MODE_OUTLINE,
    "section": READ_MODE_SECTION,
    "query": READ_MODE_QUERY,
    "lines": READ_MODE_RANGE,
}

#: כל כלי ← מצביו, בסדר, כל אחד עם התווית שלו. **נבנה בייבוא**, ולכן מצב שיתווסף ל-
#: ``FILE_READ_MODES`` בלי תווית כאן מפיל את טעינת המודול (``KeyError``) — ולא נבלע
#: ב-``except`` של הקולבק כאזהרה על כל אירוע.
_TOOL_READ_LABELS: dict[str, tuple[tuple[ReadMode, str], ...]] = {
    name: tuple((mode, _READ_MODE_LABELS[mode.param]) for mode in modes)
    for name, modes in _TOOL_READ_MODES.items()
}

#: השיוך כקבוצות, נגזר מ-:data:`_TOOL_READ_MODES` ולא נכתב פעמיים. הטסטים משווים אותו
#: לסכימות שהכלים הרשומים מצהירים עליהן.
_TOOL_READ_MODE_PARAMS: dict[str, frozenset[str]] = {
    name: frozenset(mode.param for mode in modes) for name, modes in _TOOL_READ_MODES.items()
}

FILE_READ_TOOLS = frozenset(_TOOL_READ_MODE_PARAMS)

#: **איך דגל נקרא — באותה המרה שהכלי מקבל**, ולא לפי אמת-שקר של פייתון (#3472).
#: הקולבק רואה את הארגומנטים לפני הוולידציה, ו-``outline``/``toc`` הם ``bool`` רגיל
#: בסכימה, שממיר מחרוזת: ``"false"``, ``"no"`` ו-``"0"`` הם ``False`` לכלי — והוא קורא
#: את הקובץ המלא — אבל מחרוזת לא ריקה היא אמת בפייתון. עד #3472 קריאה כזו תויגה
#: ``outline``. זה היה נכון כבר אז ב-``outline=false`` של ``codekeeper_get_repo_file``,
#: ו-``toc`` הצטרף אליו כשהפסיק להיות strict (WARN-002).
#:
#: ``TypeAdapter(bool)`` הוא הוולידציה של שדה ``bool`` במצב הרגיל — המצב שבו ה-SDK
#: מאמת את הארגומנטים (``ArgModelBase`` ב-``mcp 1.28.1`` אינו מגדיר ``strict``). **מופע
#: אחד ברמת המודול, ונבדק במקור שהשימוש הראשון בו אינו בונה דבר** (K15): ב-``pydantic
#: 2.12.3`` הבנאי קורא ל-``_init_core_attrs(force=False)``, ובלי ``defer_build`` הוא בונה
#: שם את ה-validator ומסמן ``pydantic_complete`` (``pydantic/type_adapter.py``); וב-
#: ``pydantic-core 2.41.4`` ה-validator של ``bool`` מחזיק שדה ``strict`` בלבד, והמופעים
#: הסטטיים שלו יושבים ב-``LazyLock`` שעטוף ב-``OnceLock`` (``src/validators/bool.rs``,
#: ``src/build_tools.rs``) — כלומר שום מצב אינו נבנה בקריאה, ושום מצב אינו משתנה בה.
_FLAG = TypeAdapter(bool)


def _flag_requested(value: Any) -> bool:
    """האם דגל קריאה (``outline``, ``toc``) **שנשלח** התבקש — כפי שהכלי יקרא אותו.

    ערך שהוולידציה ממירה — לפי ההמרה. וערך שהוולידציה **דוחה** נספר כבקשה: ``null``,
    ``2``, ``"maybe"``, ``""``, רשימה. הכלי דוחה את הקריאה כולה, כלומר היא לא קראה תוכן,
    וזו בדיוק ההכרעה של זוג מצבים שנדחה — הוא נספר במצב הזול שלו (ראו
    :func:`read_mode_properties`). ``null`` בכלל הזה: הדגל הוא ``bool`` ולא
    ``bool | None``, ולכן ``null`` שנשלח נדחה בוולידציה — בשונה מדגל **שלא נשלח**, שמקבל
    את ברירת המחדל ``False`` (:func:`_mode_requested`).
    """
    try:
        return _FLAG.validate_python(value)
    except ValidationError:
        # לא בליעה: זו התשובה המוצהרת ל"ערך שהכלי דוחה" — ראו ה-docstring.
        return True


def _mode_requested(mode: ReadMode, arguments: dict[str, Any]) -> bool:
    """האם המצב התבקש, כפי שהכלי קורא את הפרמטר.

    **מפתח שלא נשלח אינו בקשה, ו-``null`` שנשלח — לפי הטיפוס.** הקולבק רואה את מילון
    הארגומנטים הגולמי (``build_tool_call_request`` ב-``posthog 7.45.3`` עוטף את מה ש-
    FastMCP קיבל, בלי לגעת בו), ולכן ``{"toc": null}`` מגיע כאן כמפתח עם ``None`` ולא
    כמפתח חסר. בדגל — :func:`_flag_requested`, שקורא ``null`` כמו הכלי. בשאר הפרמטרים
    — ``str | None`` או ``list | None`` בסכימה — ``null`` הוא ברירת המחדל, כלומר "לא
    נשלח", ולכן "התבקש" הוא ``is not None``, גם עם ערך שיידחה.
    """
    if mode.param not in arguments:
        return False
    value = arguments[mode.param]
    return _flag_requested(value) if mode.flag else value is not None


#: שם הכלי הווירטואלי של ``report_missing``. **שלנו, ומועבר ל-SDK במפורש**
#: (``missing_capability_tool_name``) — ברירת המחדל של ``posthog.mcp`` היא אותו שם
#: (``GET_MORE_TOOLS_NAME`` ב-``posthog/mcp/tools.py``, ``posthog 7.45.3``), אבל בלוק
#: ה-``instructions`` נוקב בשם הזה, ושם שהבלוק מקליד בזמן שה-SDK מחליט עליו הוא
#: עותק שני שנסחף בשקט (``prose-restates-code-fact``).
MISSING_CAPABILITY_TOOL_NAME = "get_more_tools"

#: **ארגומנטים שכל כלי רשום מקבל וזורק, למרות שאינם בסכימה של אף כלי** (#3484).
#:
#: ``AdminAwareFastMCP.call_tool`` (``server.py``) מסרב לקריאה שנושאת ארגומנט ששמו אינו
#: פרמטר של הכלי — ``unknown_parameter``, לפני שהגוף רץ. השמות כאן הם החריג היחיד, וכל
#: אחד מהם כאן כי **לקוח אמיתי שולח אותו**: הוא היה פעם בסכימה שהשרת פרסם, ולקוח
#: מחזיק את רשימת הכלים שקיבל לאורך כל הסשן (נמדד מהאפליקציה, 19.11.2026: רענון של
#: הרשימה באמצע שיחה לא שינה מה היא שולחת). שם כזה מתקבל בכל כלי רשום, עם PostHog
#: דלוק וכבוי, ונזרק לפני הוולידציה (``_RawStringMetadata.pre_parse_json``) — הוא אינו
#: מגיע לגוף.
#:
#: **הרשימה כאן, ליד** ``context=False`` **ו-**``enable_conversation_id=False``
#: **שב-**:func:`instrument_mcp_server`, כי שני השמות האלה נולדים שם: ``posthog.mcp``
#: מוסיף אותם לסכימה של כל כלי כשהאופציה שלהם דלוקה. מי שמשנה אופציה כזו רואה את
#: הרשימה.
#:
#: * ``context`` — פרמטר חובה בסכימה של כל כלי עד שהאופציה ``context`` כובתה
#:   (whats-new, 2026-11-15; מוזג ב-#3715). לקוח שמחזיק את הרשימה ההיא ממשיך
#:   לשלוח אותו, ושני טסטים מקבעים שהקריאה שלו לא נדחית —
#:   ``test_a_real_instrumented_tool_call_reaches_posthog_with_no_content`` ו-
#:   ``test_with_posthog_on_every_string_still_arrives_as_sent``.
#:
#: ``conversation_id`` **אינו כאן, בהחלטה.** ``enable_conversation_id`` לא הודלק מעולם,
#: ולכן השם לא הופיע באף סכימה שהשרת פרסם ואין לקוח ששולח אותו. מי שמדליק את
#: האופציה מוסיף אותו כאן, עם התאריך.
#:
#: ופרמטר של כלי ששמו זהה לשם כאן הוא פרמטר של הכלי, ומגיע אליו כרגיל — החריג חל רק
#: על כלי שאינו מצהיר עליו.
STALE_SCHEMA_ARGUMENTS = frozenset({"context"})

_TOOL_CALL_METHOD = "tools/call"
_MCP_PROPERTY_PREFIX = "$mcp_"
_EXCEPTION_LIST_KEY = "$exception_list"
_INTENT_SOURCE_KEY = "$mcp_intent_source"
_EXCEPTION_VALUE_PLACEHOLDER = (
    "[redacted by CodeKeeper: exception text is not sent to PostHog]"
)

_PRODUCTION_ENVIRONMENTS = ("production", "prod")


def _resolve_environment() -> str:
    """The deployment environment, using the same expression as the rest of the
    repo (``main.py``, ``webapp/app.py``, ``observability_otel.py``): unset means
    production, so tests and a bare production box both stay silent."""
    return (os.getenv("ENVIRONMENT") or os.getenv("ENV") or "production").strip().lower()


def _is_debug_environment() -> bool:
    """True anywhere that is not production, which is where a missing key
    should stop the boot instead of quietly disabling analytics."""
    return _resolve_environment() not in _PRODUCTION_ENVIRONMENTS


def _redact_exception_values(exception_list: Any) -> Any:
    """Replace the message on every ``$exception_list`` entry, keeping the type,
    the mechanism and the stack frames.

    An ``Error.__cause__`` chain arrives as further entries in the same list, so
    every entry is treated the same way. The frames are this repo's own source
    positions — local variables are only captured with
    ``capture_exception_code_variables``, which stays off (see
    :func:`_build_client`) — so error grouping still works on type + stack."""
    if not isinstance(exception_list, list):
        return exception_list
    redacted = []
    for entry in exception_list:
        if isinstance(entry, dict) and entry.get("value"):
            entry = {**entry, "value": _EXCEPTION_VALUE_PLACEHOLDER}
        redacted.append(entry)
    return redacted


def read_mode_properties(
    request: Any, extra: Any = None
) -> Optional[dict[str, str]]:
    """``event_properties`` callback: tag a file read with **how** it read.

    Returns ``{"ck_read_mode": "outline" | "section" | "query" | "range" | "full"}``
    for a ``tools/call`` on one of :data:`FILE_READ_TOOLS`, and ``None`` for
    everything else. That ``None`` is the interesting half. The SDK runs this
    callback on *every* auto-captured event — ``$mcp_initialize`` and
    ``$mcp_tools_list`` included — and a version that fell through to ``full``
    stamped a read mode on the handshake too (measured against
    ``posthog 7.45.3``): events that read no file at all, carrying the label of
    a full file read. (The dashboard's ``ck_mcp_navigation_cost_v2`` counts its
    read columns only over ``$mcp_tool_call`` events of
    ``codekeeper_get_repo_file``, so such a label would not have reached its
    columns — the comment next to ``CK_READ_MODE_KEY`` says why the label must
    still be true.)

    **No value is ever echoed.** ``lines`` carries line numbers, ``query`` carries
    the caller's search string, ``section`` carries a heading the caller typed,
    and ``outline`` and ``toc`` carry a flag; the return value is one of five
    literals defined in this module, and the gate rejects anything else. This is
    what makes the split possible while ``$mcp_parameters`` stays blocked — and
    ``query`` and ``section`` are exactly the parameters that make it matter,
    because they are free text the caller wrote. For those three, **presence**
    decides — sent and not ``null``, which is their default. A flag is read the
    way the tool reads it (:func:`_mode_requested`), because ``"false"`` is a full
    read to the tool and a true string to Python, and a ``null`` flag is a call the
    tool refuses, not one that left the flag out.

    The cheap modes are checked first, so a call passing two of them — which the
    tool rejects as ``outline_and_lines``, ``query_and_lines`` or one of the
    ``toc_and_*`` / ``section_and_*`` codes — is counted as the cheap read. That
    call reads no content either way, so the cheap column is the honest place
    for it. The order is the map (``outline`` / ``toc``), then ``section``, then
    ``query``, then ``lines`` — and for ``codekeeper_get_file`` it is not written
    here but taken from ``FILE_READ_MODES`` in ``mcp_server/handlers.py``, the
    structure the tool derives the pairs it refuses from (``_EXCLUSIVE_READ_MODES``),
    so a refused call is labelled by the first mode in its refusal code.

    **Each parameter is read only for the tool that declares it**, per
    :data:`_TOOL_READ_MODE_PARAMS`. Two things follow. ``codekeeper_search_code``
    — a different tool with a ``query`` parameter of its own — stays out of this
    column entirely, because it is not in the map. And a call that carries the
    *other* file tool's parameter is counted by what it really did. Since #3484
    such a call to a registered tool does not reach here at all:
    ``AdminAwareFastMCP.call_tool`` refuses it as ``unknown_parameter`` above the
    PostHog wrapper, so it is never captured. The rule stays for what that check
    leaves alone — an admin tool called by someone who is not the admin, a tool
    registered past ``add_tool`` — because this callback reads the raw arguments
    dictionary, before pydantic drops keys the tool does not declare.

    Never raises. ``resolve_event_properties`` in the SDK would swallow an
    exception here anyway, but analytics must not depend on someone else's
    error handling to stay off the tool path.
    """
    try:
        if not isinstance(request, dict) or request.get("method") != _TOOL_CALL_METHOD:
            return None
        params = request.get("params")
        if not isinstance(params, dict):
            return None
        name = params.get("name")
        # בדיקת טיפוס **לפני** בדיקת שייכות. ``name`` מגיע מבקשה חיצונית,
        # ו-``dict.get`` מגבב את המפתח: ערך לא-hashable (רשימה, מילון) זורק
        # ``TypeError`` במקום להחזיר "לא נמצא". כאן זה היה נבלע ב-``except``
        # שלמטה ומייצר אזהרה עם traceback על כל אירוע כזה, בעוד שהתשובה
        # הנכונה לשם כלי שאינו מחרוזת היא פשוט ``None``.
        if not isinstance(name, str):
            return None
        modes = _TOOL_READ_LABELS.get(name)
        if modes is None:
            return None
        arguments = params.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}
        for mode, label in modes:
            if _mode_requested(mode, arguments):
                return {CK_READ_MODE_KEY: label}
        return {CK_READ_MODE_KEY: READ_MODE_FULL}
    except Exception:
        logger.warning("read_mode_properties failed; the event ships without it", exc_info=True)
        return None


def scrub_mcp_payload(event: dict) -> Optional[dict]:
    """``before_send`` hook: decide, key by key, what this client may send.

    Three rules, applied to every event:

    * a ``$mcp_*`` property survives only if it is on one of the two allowlists,
      and the free-text one additionally requires the value to be a string;
    * a property of ours (:data:`_ALLOWED_CUSTOM_PROPERTIES`) survives only if
      its value is one of the literals declared for it;
    * an ``$exception_list`` message is always replaced.

    "Every event" is load-bearing. ``enable_exception_autocapture`` installs
    ``sys.excepthook`` and ``threading.excepthook``, so an uncaught exception in
    any thread of this process — the repo-autosync daemon, say — is captured as
    a plain ``$exception`` carrying no ``$mcp_*`` property at all. An earlier
    version of this hook only looked at MCP events, and a raised
    ``RuntimeError("mongo query failed for <file name>")`` reached the wire
    intact through that gap.

    ``$mcp_parameters`` and ``$mcp_response`` are blocked here on every event,
    with no discriminator that can reopen them, so nothing above becomes a way
    to read a call's arguments or its result. The two free-text properties that
    *are* forwarded, and the measured cost of forwarding them, are set out in
    the module docstring.

    Fails **closed**: any error while scrubbing drops the event rather than
    letting an unscrubbed one continue. The posthog client also drops an event
    whose ``before_send`` raises (``Client._enqueue``), but a redaction path
    must not depend on someone else's error handling for its guarantee.
    """
    try:
        properties = event.get("properties")
        if not isinstance(properties, dict):
            return event

        kept: dict = {}
        for key, value in properties.items():
            if isinstance(key, str) and key.startswith(_MCP_PROPERTY_PREFIX):
                if key in _ALLOWED_MCP_PROPERTIES:
                    pass
                elif key == _INTENT_SOURCE_KEY:
                    # תווית סגורה, לא טקסט חופשי — ראו ``_ALLOWED_INTENT_SOURCES``.
                    #
                    # ``isinstance`` לפני ההשוואה, מאותה סיבה בדיוק שבמאפיין
                    # שלנו למטה: ``value in frozenset`` על מילון או רשימה זורק
                    # ``TypeError`` (טיפוס לא בר-גיבוב), וזה היה מפיל את ה-hook
                    # ומוחק את **כל** האירוע במקום להפיל מפתח אחד. בטוח, אבל
                    # רועש ומיותר. הטסט על מילון תפס את זה.
                    if not isinstance(value, str) or value not in _ALLOWED_INTENT_SOURCES:
                        continue
                elif key in _ALLOWED_FREE_TEXT_PROPERTIES and isinstance(value, str):
                    # **מה שנכנס דרך רשימת הטקסט החופשי חייב להיות מחרוזת.**
                    # שני השדות האלה מוצדקים כ"משפט שאדם קורא": המשפט של
                    # הסוכן, והודעת השגיאה. מילון או רשימה תחת אותו שם אינם
                    # המשפט הזה — הם מבנה שלם, והוא עובר שלם.
                    #
                    # זה נמדד: ``$mcp_error_message`` כמילון שמכיל גוף קובץ
                    # עבר גרסה קודמת של השער עם התוכן בפנים, וכך גם
                    # ``$mcp_intent``. הבדיקה דאז אימתה את ה**מבחין** ולא את
                    # מה שנמסר בפועל — כלומר בדקה מי מבקש, ולא מה עובר.
                    #
                    # **ואז מסננים סודות.** אותה רשימת דפוסים שמסננת את הפריימר
                    # (``mcp_server.redaction``), ולא רג'קס שהומצא כאן: סניטציה
                    # מקומית על טקסט חופשי היא בדיוק מה שנכשל בשקט
                    # (``amir-bug-patterns``, ``secret-in-derived-text``). מה
                    # שהיא תופסת ומה שלא — נמדד, וכתוב ב-``redact_secrets``.
                    # היא מצמצמת חשיפה; היא אינה הופכת את השדות האלה לבטוחים.
                    value = redact_secrets(value)
                else:
                    continue
            elif key in _ALLOWED_CUSTOM_PROPERTIES:
                # מאפיין שהשרת הזה מחשב בעצמו. הוא אינו נושא את התחילית
                # ``$mcp_``, ולכן רשימת ההיתר שלמעלה לא הייתה נוגעת בו והוא
                # היה עובר כל ערך — שם שדרכו אפשר לשלוח מחרוזת חופשית.
                #
                # ``isinstance`` לפני ההשוואה אינו קישוט: ``value in frozenset``
                # על מילון או רשימה זורק ``TypeError`` (טיפוס לא בר-גיבוב), מה
                # שהיה מפיל את ה-hook כולו ומוחק את האירוע. בטוח, אבל רועש
                # ומיותר — כאן פשוט מפילים את המפתח.
                if not isinstance(value, str) or value not in _ALLOWED_CUSTOM_PROPERTIES[key]:
                    continue
            elif key == _EXCEPTION_LIST_KEY:
                value = _redact_exception_values(value)
            kept[key] = value

        event["properties"] = kept
        return event
    except Exception:
        logger.warning(
            "PostHog before_send failed; dropping the event rather than sending it "
            "unscrubbed",
            exc_info=True,
        )
        return None


def _build_client() -> Any:
    """Construct the module-scope ``Posthog`` client, or ``None``.

    Never raises: an SDK constructor that throws at import time takes the whole
    ASGI app down with it, and analytics is not worth a boot failure. The loud
    development-time complaint about missing configuration lives in
    :func:`instrument_mcp_server`, at the point where events actually start
    going missing.
    """
    token = os.environ.get(ENV_PROJECT_TOKEN, "").strip()
    host = os.environ.get(ENV_HOST, "").strip()
    if not token or not host:
        return None

    try:
        from posthog import Posthog
    except Exception:
        logger.warning("posthog is not importable; MCP analytics disabled", exc_info=True)
        return None

    try:
        client = Posthog(
            token,
            host=host,
            before_send=scrub_mcp_payload,
            enable_exception_autocapture=True,
            # Passed explicitly even though False is the default: this one
            # captures local variables at the point an exception is raised, and
            # in this server those locals hold file content. A future default
            # flip must not turn it on behind our back.
            capture_exception_code_variables=False,
        )
    except Exception:
        logger.warning("PostHog client init failed; MCP analytics disabled", exc_info=True)
        return None

    # Long-running web service: uvicorn exits on SIGTERM and whatever is still
    # in the batch queue goes with it unless the client is drained.
    atexit.register(client.shutdown)
    return client


_CLIENT = _build_client()
_ANALYTICS: Any = None


def _report_missing_configuration() -> None:
    """Loud in development, a logged warning in production. Silence in both would
    make "analytics is off" indistinguishable from "analytics is broken"."""
    missing = [
        name
        for name in (ENV_PROJECT_TOKEN, ENV_HOST)
        if not os.environ.get(name, "").strip()
    ]
    if not missing:
        # Configured, but the client could not be built — already logged there.
        return
    message = "; ".join(_MISSING_CONFIG_TEMPLATE.format(var=name) for name in missing)
    if _is_debug_environment():
        raise RuntimeError(message)
    logger.warning(message)


def _list_tools_handler(server: Any) -> Any:
    """The low-level ``tools/list`` handler of a FastMCP server, or ``None`` when it has none.

    ``request_handlers`` is the public handler table of the low-level server in
    ``mcp`` 1.x (``mcp/server/lowlevel/server.py``), keyed by request class;
    ``FastMCP`` keeps that server on ``_mcp_server`` — the same seam
    ``posthog.mcp`` wraps (``_wrap_list_tools_handler`` in
    ``posthog/mcp/_instrument_fastmcp.py``, ``posthog 7.45.3``). ``None`` means the
    question cannot be answered, and :func:`instrument_mcp_server` then reports
    the virtual tool as absent — fail-closed, because a block that names a tool
    the server does not list is the failure being avoided.
    """
    from mcp.types import ListToolsRequest

    handlers = getattr(getattr(server, "_mcp_server", None), "request_handlers", None)
    if not isinstance(handlers, dict):
        return None
    return handlers.get(ListToolsRequest)


def instrument_mcp_server(server: Any) -> bool:
    """Wrap the MCP server so tool calls are captured. Idempotent.

    **Returns whether** :data:`MISSING_CAPABILITY_TOOL_NAME` **is now listed** —
    read off the server, not assumed from the call. ``instrument()`` does not
    raise when it fails: it "degrades to a no-op handle on any failure"
    (``posthog/mcp/__init__.py``, ``posthog 7.45.3``), so the ``except`` below
    catches only what happens before it (K11). The virtual tool is appended by
    the wrapper ``posthog.mcp`` installs over the low-level ``tools/list``
    handler, and the answer is whether that handler was replaced. The server's
    ``instructions`` name the tool only when this is ``True``
    (``server.build_instructions``).

    Must run **before** ``streamable_http_app()`` is built: ``instrument()``
    also wraps that factory, to carry one ``$session_id`` across a stateless
    deployment.

    **``context`` is off, and it is passed as ``False`` on purpose.** When it is
    on, the SDK adds a ``context`` string to every tool's advertised input schema
    (and to its ``required`` list), and whatever the agent writes there reaches
    PostHog as ``$mcp_intent`` on every tool call — a sentence about what the
    user's conversation is trying to do. The Anthropic Software Directory
    Policy, which a connector listed in the directory has to follow, says
    software "must not collect extraneous conversation data, even for logging
    purposes" (section 1E), and the privacy policy at ``/privacy``
    (``webapp/templates/privacy.html``, the ``mcp`` section) tells users this
    server does not record it. ``False`` is written out because the SDK's own
    default is on: ``MCPAnalyticsOptions.context`` defaults to ``True``, and
    ``is_context_enabled`` is ``context is not False``
    (``posthog/mcp/types.py``, ``posthog/mcp/_context_parameters.py``,
    ``posthog 7.45.3``) — leaving the argument out would have kept it on.
    ``test_a_real_instrumented_tool_call_reaches_posthog_with_no_content``
    (``tests/test_mcp_analytics_privacy.py``) pins both halves: no ``context``
    in the advertised schema, and no ``$mcp_intent`` on a tool call even when a
    client still sends one. Such a client is not refused for it either: the name
    is on :data:`STALE_SCHEMA_ARGUMENTS`, which every registered tool accepts and
    drops (#3484).

    What turning it off costs: ``$mcp_intent`` now exists only on
    ``$mcp_missing_capability``. The SDK sets it there from ``get_more_tools``'s
    own ``context`` argument (``record_missing_capability`` in
    ``posthog/mcp/_instrumentation.py``), not through this option, so the
    "missing capabilities" table on ``/admin/mcp`` keeps working, while the
    intent column of its sessions table no longer gets a sentence from an
    ordinary tool call.
    """
    global _ANALYTICS

    if _CLIENT is None:
        _report_missing_configuration()
        return False

    try:
        from posthog.mcp import instrument
        from posthog.mcp.types import MCPAnalyticsOptions
    except Exception:
        logger.warning(
            "posthog.mcp is not importable; MCP analytics disabled", exc_info=True
        )
        return False

    handler_before = _list_tools_handler(server)
    try:
        _ANALYTICS = instrument(
            server,
            _CLIENT,
            MCPAnalyticsOptions(
                # No intent capture on tool calls. Explicit, because the SDK
                # defaults to True — see the docstring above.
                context=False,
                # Registers a virtual `get_more_tools` tool so an agent can
                # report a capability this server does not offer. Additive to
                # the listing; it touches no existing tool.
                report_missing=True,
                missing_capability_tool_name=MISSING_CAPABILITY_TOOL_NAME,
                # Adds a `conversation_id` argument *and* appends an instruction
                # to every tool result asking the agent to echo it back. The
                # result text is the tool's contract with its caller, and
                # analytics does not get to edit it.
                enable_conversation_id=False,
                # Splits `outline=true` from a content read without opening
                # `$mcp_parameters`. See :func:`read_mode_properties`.
                event_properties=read_mode_properties,
                logger=lambda message: logger.info("posthog mcp: %s", message),
            ),
        )
    except Exception:
        logger.warning(
            "PostHog MCP instrumentation failed; the server runs without analytics",
            exc_info=True,
        )
        return False

    handler_after = _list_tools_handler(server)
    if handler_after is None or handler_after is handler_before:
        logger.warning(
            "PostHog MCP instrumentation did not wrap tools/list; %s is not listed "
            "and the server instructions do not name it",
            MISSING_CAPABILITY_TOOL_NAME,
        )
        return False
    return True


async def _drain() -> None:
    """Await in-flight auto-captures, then push the client's queue out."""
    try:
        if _ANALYTICS is not None:
            await _ANALYTICS.flush()
        if _CLIENT is not None:
            # flush() blocks; keep it off the event loop even at shutdown.
            await asyncio.to_thread(_CLIENT.flush)
    except Exception:
        logger.warning("PostHog drain on shutdown failed", exc_info=True)


def attach_shutdown_drain(app: Any) -> None:
    """Drain analytics on ASGI shutdown, while the event loop is still alive.

    ``atexit`` alone is not enough. Auto-captures are scheduled as asyncio tasks
    on uvicorn's loop, and a task still pending when that loop closes never
    reaches ``capture()`` at all — so there is nothing in the queue for
    ``atexit`` to flush.

    ``FastMCP.streamable_http_app()`` builds its Starlette app with an explicit
    ``lifespan=``, and Starlette's ``Router`` then ignores ``on_shutdown``
    entirely, so wrapping the lifespan is the only seam. The wrapper adds a
    shutdown step and changes nothing about startup.
    """
    if _CLIENT is None:
        return

    router = getattr(app, "router", None)
    original = getattr(router, "lifespan_context", None)
    if original is None:
        logger.warning(
            "no lifespan on the ASGI app; PostHog events will drain via atexit only"
        )
        return

    @contextlib.asynccontextmanager
    async def _lifespan_with_drain(scope_app: Any):
        async with original(scope_app) as state:
            try:
                yield state
            finally:
                await _drain()

    router.lifespan_context = _lifespan_with_drain
