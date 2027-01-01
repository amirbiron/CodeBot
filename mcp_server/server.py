"""FastMCP server wiring: tools + resources + the authenticated ASGI app.

``build_mcp`` registers the read-only tools against an injected ``Backend``.
``build_app`` returns a Starlette ASGI app (Streamable HTTP) wrapped with PAT
auth plus an unauthenticated ``/healthz`` endpoint for platform health checks.

Tools are defined as **sync** functions on purpose, and :class:`AdminAwareFastMCP`
moves each one onto a worker thread at registration — see
:func:`_offload_to_thread`. Read tools go to the loop's default executor via
``asyncio.to_thread`` — a pool this module installs at ASGI startup and sizes
from the container's **memory** quota (:func:`attach_read_pool`,
:func:`_read_pool_size`), not from ``os.cpu_count()``; write tools go to
:data:`_WRITE_POOL`, a pool of one worker, so exactly one write body runs at a
time and the queue hands them over in the order they arrived. The same
registration takes the tool's string parameters out of the SDK's JSON
pre-parse, so ``"null"`` sent as text arrives as text — see
:class:`_RawStringMetadata` (#3471).

Until #3379 this docstring claimed the SDK ran sync tools on a worker thread by
itself. **It does not**, and that wrong belief is why nobody looked: measured
against ``mcp 1.28.1``, ``func_metadata.call_fn_with_arg_validation`` calls a
sync tool as ``return fn(**arguments_parsed_dict)`` — on the event loop, with no
``to_thread`` anywhere on the path. Keeping this paragraph accurate is not
housekeeping: the wrong version of it is the whole reason the bug survived.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import difflib
import functools
import inspect
import json
import logging
import os
import pathlib
import re
import shlex
import time
from concurrent.futures import ThreadPoolExecutor
from types import NoneType, UnionType
from typing import Annotated, Any, NamedTuple, Union, get_args, get_origin, get_type_hints

import pydantic_core
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.tools import Tool
from mcp.server.fastmcp.utilities.func_metadata import FuncMetadata
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, Field
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.routing import Route

from services import doc_sections
# The ceiling on one full-file read, and therefore on one parse — imported
# rather than copied so the read pool's memory budget follows it. The module
# imports only the standard library at top level (checked), so this does not
# pull anything heavy into the MCP process at import.
from services.git_mirror_service import MAX_FILE_SIZE_FOR_DISPLAY

from . import answer_fit, answer_size, docs_handlers, handlers, note_view, read_batch, reminder_time, repo_handlers
from .backend import LEAN_NOTE_FIELDS, file_read_answer
from .handlers import StrictInt, StrictLines
from .limits import (
    BODY_TOO_LARGE,
    DEFAULT_MAX_REQUEST_BYTES,
    DEFAULT_RATE_LIMIT_PER_MINUTE,
    RATE_LIMITED,
    BodySizeLimitMiddleware,
    ToolRateLimiter,
)
from .analytics import (
    MISSING_CAPABILITY_TOOL_NAME,
    STALE_SCHEMA_ARGUMENTS,
    attach_shutdown_drain,
    instrument_mcp_server,
)
from .auth import (
    EXEMPT_PATHS,
    PATAuthMiddleware,
    current_user_id,
    has_write_scope,
    is_admin_user,
    require_admin,
    require_write,
)
from .client_identity import connected_client_name
from .redaction import redact_secrets
from .downloads import DOWNLOAD_PATH, agent_download_route
from .primer import agent_primer_route
from .public_url import public_base_for
from .uploads import UPLOAD_PATH, agent_upload_route
from mcp_uploads import MAX_PENDING_UPLOADS, UPLOAD_TTL_SECONDS
# המודול ולא השם: התקרה נקראת ב-``build_mcp``, ברישום (``description_limit``), מאותו
# מקום שהאכיפה קוראת אותה בזמן הקריאה — ``description_length_error`` באותו מודול.
import file_description
# שרשורי התגובות על פתקים — התקרות שתיאורי הפרמטרים נוקבים בהן, מהמקור שאוכף אותן.
import note_threads

# ---------------------------------------------------------------------------
# בלוק ה-``instructions`` שהשרת מחזיר ב-``initialize``.
#
# **הוא השילוט בכניסה, לא המדריך.** עם טעינת כלים מושהית זה מה שהסוכן רואה
# בתחילת הסשן, לצד שמות הכלים — התיאורים נטענים רק כשהוא מחפש כלי. כלי שהבלוק
# אינו מזכיר כמעט לא מתגלה: 16 קריאות במקום באץ', קובץ של 800KB במקום מפה. לכן
# נכנסים אליו רק ניתוב בין כלים אחים, פרוטוקולים חוצי-כלים ועובדות מפתיעות,
# מקובצים לפי משימה; פרטי פרמטרים, קודי שגיאה ותקרות נשארים בתיאורי הכלים.
#
# **והתקרה של הלקוח קובעת את האורך, לא הרצון.** :data:`CLIENT_INSTRUCTIONS_MAX_CHARS`
# — מה שמעבר לה אינו מגיע לסוכן כלל. טיוטה של 3,976 תווים נחתכה אצל Claude Code
# באמצע המשפט על ``not idempotent``, ו-11 מ-32 הכלים נפלו אחרי החיתוך.
#
# **שלושה חלקים נבנים ולא מוקלדים:** רשימת הריפואים שהכלי מגיש
# (``docs_handlers.served_docs_repos``), תקרת הבאץ' של השרת הזה
# (``AdminAwareFastMCP.batch_item_cap``), והמשפט על הכלי הווירטואלי — רק כשהוא
# באמת ברשימה (``analytics.instrument_mcp_server``). מי שמוסיף כלי מוסיף אותו
# גם כאן: ``tests/test_mcp_instructions.py`` משווה את השמות שבתוך התקרה ל-
# ``tools/list`` של אדמין, ונופל על כלי שחסר או על שם שאינו רשום.
# ---------------------------------------------------------------------------

#: כמה תווים מבלוק ה-``instructions`` הלקוח מעביר לסוכן. **מקור אחד** לאזהרה
#: בעליית השרת (:func:`_warn_if_instructions_exceed_cap`) ולטסט.
#:
#: **הלקוח:** Claude Code. **המקור:** ה-changelog של Claude Code, גרסה 2.1.296 (2026-10-09):
#: *"Changed the default limit on MCP tool descriptions sent up front and on MCP server
#: instructions from 2,048 to 4,096 characters"* (``code.claude.com/docs/en/changelog``,
#: נקרא ב-2026-10-13). עד הגרסה הזו התקרה הייתה 2,048. ``code.claude.com/docs/en/mcp``,
#: הסעיף "Tool search for MCP server authors" (נקרא ב-2026-10-29), מתאים ל-changelog: 4,096
#: ל-``instructions`` ולתיאור של כלי שנטען מראש, ו-16,384 לתיאור של כלי שנטען דרך tool
#: search. המשתנה ``CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH`` (מ-v2.1.280) קובע מספר אחד
#: לשתי התקרות, לכל השרתים בסשן. **לקוח ישן מ-2.1.296 עדיין חותך ב-2,048**, ובלוק
#: ארוך מזה מגיע אליו בלי סופו — ולכן הבלוק נשאר קצר ככל האפשר, והחלק האחרון בו הוא כלי
#: הריפו של האדמין. **את הערך עצמו לא נמדד בלקוח**; הוא מהתיעוד. בלקוחות אחרים התקרה
#: לא נמדדה.
#:
#: **ב-claude.ai השדה כן מגיע לסוכן.** נצפה ב-2026-12-20: בשיחה ב-claude.ai הסוכן ציטט
#: את הבלוק כולו, עד השורה האחרונה, וגם את החלקים שנבנים רק בעליית השרת (רשימת הריפואים,
#: תקרת הבאץ', המשפט על הכלי הווירטואלי) — כלומר הוא קיבל אותו מהשרת, ולא קרא אותו
#: מהקוד. הבלוק עבר שם בלי חיתוך, אבל מעבר לזה התקרה של claude.ai לא נמדדה. ולפי מה
#: שהסוכן דיווח באותה שיחה, הבלוק לא היה אצלו בהודעה הראשונה, אלא הופיע כמה הודעות
#: אחריה — ולכן אין להניח שהוא שם מהתור הראשון. ההנחה הקודמת, שהשדה אינו מגיע כלל,
#: נשענה על ``anthropics/claude-ai-mcp#93`` (אישו, לא תיעוד רשמי), והתצפית סותרת אותה.
CLIENT_INSTRUCTIONS_MAX_CHARS = 4_096


def _serves_sentence(repos: list[str]) -> str:
    """``" It serves A and B."`` — רשימה באנגלית רגילה, או ``""`` כשאין ריפו מוגש."""
    if not repos:
        return ""
    if len(repos) == 1:
        listed = repos[0]
    else:
        listed = ", ".join(repos[:-1]) + " and " + repos[-1]
    return f" It serves {listed}."


def build_instructions(
    *,
    docs_repos: list[str],
    batch_item_cap: int,
    missing_capability_tool: str | None,
    mirrored: bool = True,
) -> str:
    """בלוק ה-``instructions`` — הנוסח הקבוע, והחלקים שנגזרים מהשרת שנבנה.

    ``missing_capability_tool`` הוא שם הכלי הווירטואלי כשהוא **באמת** ב-``tools/list``,
    ו-``None`` אחרת; בלוק שנוקב בכלי שאינו קיים הוא בדיוק מה שהשומר בא למנוע. מאותה
    סיבה ``mirrored=False`` — שרת בלי ``repo_backend`` — משמיט את כלי המראה ואת כלי
    התיעוד, שאינם נרשמים אז (``_register_repo_tools``, ``_register_docs_tools``),
    ומשאיר את פתקי הריפו, שנרשמים תמיד.
    """
    missing = (
        f" Missing a tool? Call {missing_capability_tool}." if missing_capability_tool else ""
    )
    docs = (
        "Docs (all users): codekeeper_docs_get_section reads one section "
        '(no section = headings; section="K11" works), or with whole_document=true '
        "the whole file, paged."
        + _serves_sentence(docs_repos)
        + "\n"
        "\n"
        if mirrored
        else ""
    )
    mirror = (
        "- codekeeper_list_repos; codekeeper_list_repo_tree; codekeeper_search_repo "
        "(literal, path+line), then codekeeper_get_repo_file with lines= around it, "
        "or outline=true for a map.\n"
        f"- codekeeper_read_batch reads up to {batch_item_cap} sections and files in "
        "one call.\n"
        if mirrored
        else ""
    )
    return (
        "CodeKeeper: the user's saved files (code, Markdown), sticky notes and "
        "collections; admins also get mirrored GitHub repos. Writes need write "
        "permission.\n"
        "\n"
        "Files\n"
        # בלי הדוגמה ``handof`` / ``handoff`` שישבה כאן: היא הועתקה מתיאור הכלי, ששם היא
        # נשארת, והמקום שהתפנה הוא מה שהכניס את ``codekeeper_multi_edit_file`` לתקרה
        # (``CLIENT_INSTRUCTIONS_MAX_CHARS``). הכלל עצמו — מילים שלמות — נשאר כאן.
        "- Find: codekeeper_search_code matches whole words only; codekeeper_list_files "
        "lists all.\n"
        '- Read: codekeeper_get_file, whole only when needed; else lines=[a, b], '
        'query="..." (substring) or, on Markdown, toc=true then section="...". '
        "Pass file_id between steps (same version).\n"
        "- Write: codekeeper_save_file for new names only; codekeeper_edit_file / "
        "codekeeper_multi_edit_file (several edits, one version) / "
        "codekeeper_append_file keep versions (codekeeper_list_versions); stale "
        "description: codekeeper_update_file_description.\n"
        "- Collections: codekeeper_list_collections, codekeeper_get_collection, "
        "codekeeper_get_collection_items; saving adds to none, "
        "codekeeper_add_to_collection does.\n"
        "\n"
        "Notes\n"
        "- codekeeper_search_notes with search_content=true (most are untitled); "
        "codekeeper_get_note reads one by id.\n"
        "- codekeeper_list_notes (file); codekeeper_list_boards, then "
        "codekeeper_list_board_notes with include_content=false.\n"
        "- codekeeper_create_note / codekeeper_create_board_note; "
        "codekeeper_note_str_replace for a small edit (not idempotent: on conflict "
        "re-read with codekeeper_get_note); codekeeper_update_note replaces the "
        "whole body. History: codekeeper_list_note_versions, "
        "codekeeper_get_note_version.\n"
        "- Threads: codekeeper_comment_note comments on a note; codekeeper_get_note reads its "
        "threads.\n"
        # תזכורת אחת לפתק, וקביעה מחליפה — העובדה המפתיעה, ולכן היא כאן ולא רק בתיאור הכלי.
        "- Reminder (one per note; setting replaces it): codekeeper_set_note_reminder, "
        "codekeeper_cancel_note_reminder.\n"
        "- Show the user a note in the conversation: codekeeper_show_note.\n"
        "\n"
        + docs
        + "Failures: 502/503/dropped connection = mid-deploy; retry in a minute. "
        "ok:false is an answer: act on its code."
        + missing
        + "\n"
        "\n"
        "Repos (admins only)\n"
        + mirror
        + "- codekeeper_list_repo_note_paths, then codekeeper_list_repo_notes; "
        "codekeeper_create_repo_note."
    )


#: מזהה בטקסט — אסימון שלם, כדי ש-``codekeeper_get_note`` לא "יימצא" בתוך
#: ``codekeeper_get_note_version``.
_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")


def _warn_if_instructions_exceed_cap(text: str, tool_names: set[str]) -> None:
    """אזהרה אחת בעליית השרת כשהבלוק ארוך מהתקרה — **עם שמות הכלים שנפלו מעבר לה**.

    הלקוח חותך בשקט, ולכן זה המקום היחיד שבו החיתוך נראה. הטסט מחזיק את תצורת
    הייצור מתחת לתקרה; האזהרה היא למה שהטסט אינו רואה — פריסה עם רשימת ריפואים
    ארוכה יותר, או מכסת קצב אחרת.
    """
    if len(text) <= CLIENT_INSTRUCTIONS_MAX_CHARS:
        return
    head = set(_IDENTIFIER.findall(text[:CLIENT_INSTRUCTIONS_MAX_CHARS]))
    named = set(_IDENTIFIER.findall(text)) & tool_names
    lost = sorted(named - head)
    logger.warning(
        "mcp instructions are %d characters, over the %d a client shows by default "
        "(CLIENT_INSTRUCTIONS_MAX_CHARS); tool names past the cut: %s",
        len(text),
        CLIENT_INSTRUCTIONS_MAX_CHARS,
        ", ".join(lost) or "none",
    )


# תיאור הפרמטר ``lines``, משותף לשני הכלים שתומכים בקריאת טווח.
# מוגדר פעם אחת כדי ששני הכלים לא יתארו את אותה סמנטיקה בשתי גרסאות —
# אסימטריה בין הקבצים השמורים לבין הריפואים היא בדיוק מה שהפרמטר הזה
# נועד להימנע ממנו.
_RANGE_DOC = (
    "Pass lines=[start, end] to read only that range (1-indexed, both ends "
    "included) instead of the whole file; the reply then carries a `range` "
    "block with the file's total_lines so you know what you did not get. "
    "An `end` past the end of the file is clipped; a start past it is an error."
    # **תקרת התשובה, במשפט אחד לשני הכלים** (#3460): הפירוט ב-``docs/mcp-server.rst``
    # (``mcp-answer-size``), וה-``hint`` שבסירוב אומר מה לבקש. קצר בכוונה — כל תו כאן
    # נספר פעמיים, בתיאור של ``codekeeper_get_file`` ושל ``codekeeper_get_repo_file``,
    # מול ``_TOOL_DESCRIPTION_MAX_CHARS``.
    " An answer too big for one reply is cut at a line (range.truncation_reason) "
    "or refused with a hint."
)

# תיאור הפרמטר ``outline``, ותיאור הפרמטר ``symbol``.
#
# **למה הם כאן ולא בתוך תיאור הכלי.** שני הבלוקים האלה ישבו בתוך
# ``description`` של ``codekeeper_get_repo_file``, והביאו אותו ל-2,482 תווים —
# פי 3.8 מהכלי השני בגודלו (652) ופי שמונה מהחציון (303). לקוח MCP שחותך
# תיאור ארוך חותך את **הסוף**, ונמדד בפועל שהתיאור הגיע לסוכן חתוך באמצע
# המשפט על RST ועל ``symbol=`` — כלומר שני פיצ'רים עבדו ואף לקוח לא קרא
# עליהם. תיאור פרמטר יושב ב-``inputSchema`` ולא ב-``description``, ולכן
# הוא אינו מתחרה על אותו תקציב.
#
# **וזו העברה, לא קיצור.** אף משפט לא נמחק: סך שלושת השדות גדול מהתיאור
# שקדם להם. כל משפט כאן נולד מבאג אמיתי ויש עליו טסט ב-
# ``tests/test_mcp_server_build.py`` — מחיקה הייתה מחזירה את מחלקת הכשל.
#
# .. warning::
#
#    **מה שנמדד הוא שהשרת שולח את התיאורים האלה במלואם** ב-``inputSchema``
#    (‏``mcp==1.28.1``, עם ריצת בקרה שבלי ``Field`` השדה חוזר ``None``) —
#    ולא מה שלקוח מציג מהם. נצפה לקוח שמקצר תיאור פרמטר לכ-120 תווים
#    בשורת סיכום, ובאותו לקוח תיאור כלי בן 2,482 תווים הגיע שלם. אם
#    יתברר שזו ההתנהגות הרווחת, הפיצול הזה אינו הפתרון והחלופה היא כלי
#    אאוטליין נפרד, שם הטקסט חוזר להיות תיאור כלי.
#
# הסיומות נקובות במפורש ולא רק "Python only": סוכן ששואל אם ``.pyi`` נתמך
# לא יכול היה לענות מהתיאור, בזמן ש-``docs/mcp-server-retrieval.rst`` כן מפרט אותן.
# הרשימה נאכפת מול ``outline._SCANNERS`` בטסט, כדי ששפה שתתווסף לטבלה בלי
# שהתיאור יעודכן לא תהפוך לפיצ'ר שאף לקוח קורא לו.
#
# ``page/per_page`` נאמר כאן ראשון ובמפורש, כי הוא היה המשפט היחיד בתיאור
# שלא היה עליו אף טסט — ומשום כך נשמט בטיוטה הראשונה של הפיצול בלי שאף
# בדיקה שמה לב. עמוד ראשון שנראה כמו כל המפה הוא כשל שקט:
# ``OUTLINE_PER_PAGE_DEFAULT`` הוא 100, ולכן 486 הסימבולים שנמדדו על
# הקובץ הצפוף בקורפוס הם חמישה עמודים.


# תיאור פרמטר הצבע, **נגזר מהפלטה ולא מוקלד**. הפלטה חיה ב-
# ``sticky_notes_target.NOTE_COLORS``, וטקסט שמונה את הצבעים ביד היה
# מתיישן בשקט בצבע הבא שיתווסף — הסוכן היה ממשיך לראות רשימה חלקית בלי
# שאף בדיקה תשים לב. כאן הוא מתעדכן מאליו.
def _build_note_color_doc() -> str:
    from sticky_notes_target import NOTE_COLOR_ORDER

    names = ", ".join(NOTE_COLOR_ORDER)
    return (
        "Note colour: a palette id (" + names + ") or any CSS hex. A hex that "
        "matches a palette shade is stored as its id. A note read back carries "
        "its colour once: color_id for a palette colour, otherwise color (hex); "
        "rows without bodies (include_content=false) carry both. An invalid value "
        "is refused with the list of valid ids."
    )


_NOTE_COLOR_PARAM_DOC = _build_note_color_doc()


# תיאור פרמטר השם של ``codekeeper_update_note``. **נפתח במה שסוכן חייב לדעת לפני שהוא שולח** — שם ריק
# מוחק, ושם חייב להיות פנוי — כי לקוח שמקצר תיאורי פרמטרים מציג רק את תחילתם. **התקרה נשתלת מ-``MAX_NOTE_TITLE``** ולא מוקלדת
# (``prose-restates-code-fact``): התיאור רץ בזמן ריצה, ולכן הוא נבנה מהקבוע עצמו. הכללים —
# ``handlers.update_note`` (הנירמול והמחיקה) ו-``backend.update_note`` (הייחודיות והתשובה).
def _build_update_note_title_doc() -> str:
    from sticky_notes_target import MAX_NOTE_TITLE

    return (
        "New name for the note; an empty string removes it. Must be unique on its board, and "
        "on its file in a mirrored repo: a taken name is refused as duplicate_title and nothing "
        "of this call is written. A note on a saved file or in the archive has no such rule. "
        "Trimmed and joined to one line, then cut to " + str(MAX_NOTE_TITLE) + " characters, as "
        "on create. A successful answer to a call that sent it carries note.title as stored, "
        "or null when the name was removed."
    )


_UPDATE_NOTE_TITLE_PARAM_DOC = _build_update_note_title_doc()

# תיאור הפרמטר ``decided_without_you`` — **אחד, משותף לחמשת הכלים שכותבים פתק**: ``codekeeper_create_note``,
# ``codekeeper_create_board_note``, ``codekeeper_create_repo_note``, ``codekeeper_update_note`` ו-
# ``codekeeper_note_str_replace``. **נפתח במתי להדליק**, כי לפיו סוכן מחליט, ולקוח שמקצר תיאורי פרמטרים מציג רק את
# תחילתם; והוא מפורט ולא מתומצת, כי ההחלטה תלויה בהבנה מה נחשב "החלטת מוצר". שמות הסירובים נשתלים מהקבועים שהקוד
# מחזיר. ההתנהגות — ``handlers._decision_stamp_request`` (מה מדליק ומה נדחה) ו-``backend.update_note`` (ארכיון, כתיבה
# אחת). **התיאור אומר במפורש שעריכה ותשובה בשרשור אינן מכבות:** הניסוח הקודם ("the user turns it off by hand once they
# have handled them, by editing the note or answering in its threads") נקרא כאילו העריכה עצמה היא הכיבוי.
def _build_decided_without_you_doc() -> str:
    return (
        "Set true when this note holds product decisions you made on your own and the user has not "
        "decided on yet — for example an implementation plan where you chose a behavior, a default, a "
        "name, a limit or a trade-off without asking. It lights a 'decided without you' stamp on the "
        "note in the web UI, so the user sees there are decisions waiting for them. Only the user turns "
        "it off, by hand in the web UI, once they have handled the decisions: nothing an agent does "
        "clears it — not editing the note, not replying in its threads, and not false here, which is "
        "refused (" + handlers.DECIDED_WITHOUT_YOU_USER_ONLY + "). "
        "Lighting it again on a note the user has already seen brings the stamp back over the text, "
        "because the decisions in it are new. "
        "A note in the archive cannot be stamped (note_archived), and nothing of that call is written. "
        "Lighting is not an edit: it does not move updated_at and keeps no version. The note in the "
        "answer, and in codekeeper_get_note, then carries decided_without_you_at — when it was lit."
    )


_DECIDED_WITHOUT_YOU_PARAM_DOC = _build_decided_without_you_doc()

# תיאור הפרמטר ``layout_debug`` של ``codekeeper_show_note``. **נפתח במתי להשתמש** — רק כשהמשתמש מבקש,
# כי זה כלי לבדיקה במכשיר ולא חלק מההצגה — ולקוח שמקצר תיאורי פרמטרים רואה בדיוק את זה.
_LAYOUT_DEBUG_PARAM_DOC = (
    "Only when the user asks for layout measurements (to check how the view fits a device). "
    "Shows live layout numbers over the note view — visible area, window, screen, the frame "
    "and safe areas the host reported, the editor box. Numbers only, never the note's text."
)

# תיאורי ``section`` ו-``query`` של ``codekeeper_show_note``. **נפתחים במתי להשתמש** — כמו
# ``layout_debug`` — כי לקוח שמקצר תיאור רואה רק את ההתחלה. כללי ההתאמה הם של ``codekeeper_get_file``
# (``handlers._note_highlight``), ולכן יש אליהם הפניה בשם הכלי ולא עותק שלהם.
_SHOW_NOTE_SECTION_DOC = (
    "When you are explaining one part of the note: the heading to open the view at. The view "
    "scrolls to it and frames the whole section — the heading down to the next heading of the "
    "same or a higher level. Heading matching is exactly codekeeper_get_file section=: a heading "
    "that is not found answers section_not_found with suggestions, one that appears twice "
    "answers ambiguous_section with candidates, and no view is shown then. Not together with query "
    "or marks."
)
_SHOW_NOTE_QUERY_DOC = (
    "When you are explaining a phrase in the note, or the note has no headings: text to mark. The "
    "view marks every occurrence and scrolls to the first; with more than one it shows previous / "
    "next. Matching is exactly codekeeper_get_file query= (plain case-insensitive substring, one "
    "line), except that no occurrence answers no_match — not an empty result — and no view is "
    "shown then. Not together with section or marks."
)
# תיאור ``marks`` — כמה סימונים בכרטיס אחד (``handlers._note_marks_answer``). נפתח במתי להשתמש, כמו שני הקודמים,
# והתקרה נכנסת מהקבוע עצמו (``prose-restates-code-fact``: פרוזה שרצה בזמן ריצה נבנית מהקבוע).
_SHOW_NOTE_MARKS_DOC = (
    "When you are explaining several parts of the note at once: a list of marks, each {\"section\": "
    "heading} or {\"query\": text}, matched exactly as section= and query=. One view frames every "
    "section and highlights every phrase, and previous / next go through all of them in the note's "
    f"order. Up to {handlers.SHOW_NOTE_MAX_MARKS} marks. A list of one mark answers exactly like "
    "section= or query=, refusals included. With two or more, a mark that is not marked is listed "
    "in not_marked by its index in this list, with the error section= or query= would give it "
    "alone, and the view marks the rest. When none of them is marked there is no view: "
    "marks_not_found when every one was checked against the note and refused (section_not_found; "
    "ambiguous_section — the heading is there more than once, so mark it by query; no_match), "
    "otherwise the error of the first mark that could not be checked, with its index. Not "
    "together with section or query."
)


def _marks_item_schema(schema: dict[str, Any]) -> None:
    """הסכימה של פריט ב-``marks`` — **בענף של הרשימה**, ולא לצד ה-``anyOf``.

    ``list[Any] | None`` נבנה כ-``anyOf`` של רשימה (``"items": {}``) ושל ``null``, ו-``json_schema_extra`` במילון היה
    מוסיף את ``items`` לצד ה-``anyOf``: תקין ב-JSON Schema, אבל מי שקורא את ענף הרשימה רואה שם "כל ערך". לכן הפונקציה
    מציבה את ``handlers.MARK_JSON_SCHEMA`` בענף עצמו (נמדד על ``pydantic 2.12.3``: הפונקציה מקבלת את הסכימה של השדה,
    עם ה-``anyOf``).
    """
    for branch in schema.get("anyOf", ()):
        if isinstance(branch, dict) and branch.get("type") == "array":
            branch["items"] = handlers.MARK_JSON_SCHEMA

# תיאור הפרמטר ``include_content``, משותף לשני כלי הרשימה שמקבלים אותו
# (``codekeeper_list_notes`` ו-``codekeeper_list_board_notes``). קבוע אחד,
# מאותו נימוק שמאחורי ``_RANGE_DOC``: שני נוסחים לאותה סמנטיקה נסחפים.
#
# **למה הפרמטר קיים.** לוח של 18 פתקים חזר ב-64,691–66,416 תווים — כ-130KB,
# מתחת ל-``OUTPUT_BYTE_BUDGET`` של השרת, ומעל מה שלקוח מציג — כדי להגיע
# לפתק אחד של 4,997 תווים. סוכן בלי shell לא יכול היה לקרוא את הפתק בכלל.
# הזרימה שהפרמטר פותח היא רשימה קטנה ואחריה ``codekeeper_get_note``.
#
# **היחידה נקובה במפורש, ובבתים.** הכלל בפרויקט הוא בתים נמדדים על המטען
# האמיתי ולא ספירת תווים — בפתק עברי ההפרש הוא פי שניים (ראו
# ``backend._as_note_summary``).
#
# **רשימת השדות נגזרת מ-``LEAN_NOTE_FIELDS`` ולא מוקלדת**, מאותו נימוק שמאחורי
# ``_build_note_color_doc``: רשימה שמוקלדת ביד מתיישנת בשקט בשדה הבא
# שיתווסף, והסוכן ממשיך לקרוא רשימה חלקית בלי שאף בדיקה תשים לב.
_LEAN_NOTE_FIELDS_DOC = ", ".join(LEAN_NOTE_FIELDS)

_INCLUDE_CONTENT_PARAM_DOC = (
    "true, the default, returns every note with its content. false returns each note without "
    "its body: only " + _LEAN_NOTE_FIELDS_DOC + ". content_bytes is the size of the "
    "stored body in UTF-8 BYTES (a Hebrew note is about twice its character count), "
    "which is exactly the size of the content codekeeper_get_note returns for it. "
    "open_threads is how many open comment threads the note has (null: not counted). "
    "decided_without_you_at is when an agent lit the decided-without-you stamp on the note "
    "(it holds product decisions the user has not made yet), null when it is off. "
    "Use false on a board or file you have not read yet — a full listing too big for "
    "one reply is refused (answer_too_large) — then read the notes you need one at a "
    "time with codekeeper_get_note by id."
)

_OUTLINE_PARAM_DOC = (
    "A map of the file instead of its content, paged with page/per_page — a "
    "long map runs to several pages, and page 1 alone is not the whole file. "
    "Python (.py, .pyi) gives functions and classes with dotted names "
    "(Class.method, outer.inner); HTML/Jinja templates (.html, .htm, .jinja, "
    ".jinja2, .j2) give flat names — {% block %} and {% macro %}, elements "
    "with an id as tag#id, and the definitions inside a <script> or <style> "
    "block, so a long block is a map and not just a boundary; CSS (.css) "
    "names each block by its selector or at-rule text, so @media "
    "(max-width: 768px) is findable with its own line range, and a minified "
    "file gives every block the one line it really sits on; RST (.rst) gives "
    "the heading tree with dotted names — the hierarchy comes from the order "
    "the adornment characters appear in that file, not from the character "
    "itself — plus every .. _label: target as its own one-line symbol named "
    "_label, so a broken :ref: is findable by the name it points at. Any "
    "other suffix returns status no_outline."
    # ההפניה נבנית ב-``repo_backend._with_section_redirect`` מהמדיניות של
    # ``codekeeper_docs_get_section``, ולכן המשפט אינו מונה סיומות או ריפואים:
    # רשימה כזו כאן הייתה עותק שני של המדיניות, והוא היה נסחף ממנה.
    " When a no_outline answer carries read_with, call that tool with "
    "read_with_arguments as given — it returns this file's heading tree."
)

#: תיאור הפרמטר ``ref`` בשלושת הכלים שמקבלים אותו: ``codekeeper_get_repo_file``,
#: ``codekeeper_list_repo_tree`` ו-``codekeeper_docs_get_section``. בתיאור
#: הפרמטר ולא בתיאור הכלי, כי תיאור הכלי כבר נחתך פעם אצל הלקוח. **המשפט עצמו
#: אינו כתוב כאן:** הוא ``repo_handlers.MIRROR_REFRESH_NOTE``, אותו מקור שממנו
#: נבנית ההודעה של ``ref_not_mirrored`` — ושם כתוב גם איזה קוד מגדיר את
#: המדיניות שהוא מתאר, ואילו טסטים מקבעים אותה. ואחריו התקרה על האורך, מהקבוע
#: (``docs_handlers.MAX_REF_CHARS``; הנימוק שם), כמו המשפט על ``path_too_long`` בתיאור
#: ה-``path`` של כלי התיעוד.
_REF_PARAM_DOC = (
    repo_handlers.MIRROR_REFRESH_NOTE
    + f" A ref longer than {docs_handlers.MAX_REF_CHARS} characters is refused as "
    "ref_too_long, before anything is read."
)

# ``symbol=`` ישב בתוך המשפט של פייתון, ומיד אחריו בא המשפט שאומר ש-HTML
# נותן שמות **שטוחים** — סוכן שקרא את זה קשר את הפילטר לשמות מנוקדים ולא
# ניסה אותו על ``@media``. נמדד שעל הקובץ הצפוף בקורפוס ``symbol="@media"``
# מצמצם 486 סימבולים בחמישה עמודים לשישה בעמוד אחד, ובכל זאת הפילטר נשכח
# בסשן שבו הוא תועד. הדוגמאות הן מה שגורם לסוכן להשתמש בזה, ולכן הן נבדקות
# ולא רק המילה ``symbol=``.
#
# **וההבטחה היא הכלה ולא תחילית.** ניסוח קודם אמר ש-``symbol="_"`` מחזיר
# "only the RST label targets", ונמדד שהוא מחזיר 29 תוויות **ו-133 שורות
# שאינן תוויות** ב-79 קבצים. הבטחה שהקוד אינו מקיים גרועה מהיעדר הבטחה.
#
# ה-escape ב-``services.backup\\_service`` הוא תו אמיתי בכותרת של עמוד
# autodoc, ולא קישוט: בלעדיו ``symbol="backup_service"`` נראה כאילו הוא
# אמור למצוא את העמוד, והוא אינו מוצא.
_SYMBOL_PARAM_DOC = (
    # ``full name`` נשמר במפורש מהניסוח הקודם ("symbol= filters on that full
    # name"), כי הוא נושא מידע: הסינון הוא על השם המנוקד השלם ולא על החלק
    # האחרון שלו, ולכן ``symbol="method"`` מוצא גם ``Class.method``.
    # ההשוואה משפט-משפט מול הנוסח הישן היא מה שהעלתה שהוא נשמט.
    "Narrows the outline to entries whose full name contains this substring, "
    "case-insensitively. It works on every language's names, not just the "
    "dotted Python ones: symbol=\"@media\" returns only the media queries "
    "with their ranges, and symbol=\"#\" only the names carrying an id. "
    "Matching is by substring in every language, so on RST symbol=\"_\" "
    "returns the .. _label: targets and also any heading containing an "
    "underscore; and an RST heading is the source text rather than the "
    "rendered text, so an autodoc page is named services.backup\\_service "
    "module and symbol=\"backup_service\" does not match it."
)

# תיאור פרמטר ה-``path`` של ``codekeeper_docs_get_section``, **נגזר מטבלת
# המדיניות ולא מוקלד לצידה**. אותו נימוק בדיוק שמעל ``_build_note_color_doc``:
# רשימה שנכתבת ביד מתיישנת בשקט בריפו הבא שיתווסף, והסוכן ממשיך לראות רשימה
# חלקית בלי שאף בדיקה תשים לב.
#
# **והגזירה מהטבלה הסטטית ולא מ-``MCP_DOCS_REPO``.** קריאת משתנה סביבה בזמן
# ייבוא היא ``import-time-side-effects``, ותיאור הכלי היה משתנה בין פריסות —
# כלומר שני לקוחות היו קוראים שני חוזים שונים לאותו כלי. מה שה-ENV קובע
# נאמר בתיאור במילים, בלי למנות ממנו.


def _build_docs_path_doc() -> str:
    parts = []
    for repo, policy in docs_handlers.DOCS_PATH_POLICY.items():
        root = policy.root
        where = f"under {root}/" if root else "at the repo root"
        parts.append(f"{repo} — {where}, {policy.suffix}")
    return (
        "Which file to read. Each repo decides where its docs live and in what "
        "format: " + "; ".join(parts) + ". Give a full path "
        "(docs/mcp-server.rst, bugbot-rules/race-toctou.md) or a bare slug "
        "(mcp-server, CRITICAL-PATTERNS) and the root and the suffix are "
        "filled in. A slug that already contains a slash is taken as written, "
        "so a file in a sub-directory of a repo rooted at docs/ needs its full "
        "path. Asking a repo for the format it does not serve is refused with "
        "suffix_not_allowed plus the list it does serve — it is never looked "
        "up silently under the other suffix. Which repos are reachable at all "
        "is MCP_DOCS_REPO, and its first entry is the default; a repo that "
        "env allows but this tool has no path rule for is refused with "
        "repo_not_configured. A path longer than "
        f"{docs_handlers.MAX_PATH_CHARS} characters is refused with "
        "path_too_long before anything reads it — the longest real path in "
        "any served repo is under 120 characters. A path that resolves outside "
        "the repo's docs root is refused with path_outside_root (the root is "
        "in the answer), and a repo this host has no mirror of with "
        "repo_not_mirrored — an operator matter, not a wrong file name."
    )


_DOCS_PATH_PARAM_DOC = _build_docs_path_doc()

#: תיאור הפרמטר ``section`` של ``codekeeper_docs_get_section``.
#:
#: **הפירוט יושב כאן ולא בתיאור הכלי, וזו הכרעה שנמדדה.** תיאור הכלי נחתך
#: אצל הלקוח, והתקרה ב-``tests/test_mcp_server_build.py`` חלה עליו בלבד —
#: כלומר טקסט שעובר לתיאור פרמטר יוצא מהספירה. זה אותו תיקון בדיוק שנעשה
#: ל-``codekeeper_get_repo_file`` כשהתיאור שלו הגיע ל-2,482 תווים ונחתך
#: בדיוק בקטעים על RST ועל ``symbol=``: **העברה, לא מחיקה.**
#:
#: **ומה שההעברה אינה מבטיחה, כי ההסתייגות כתובה באותו מקום שממנו לקחנו
#: את התקרה.** האזהרה ליד ``_TOOL_DESCRIPTION_MAX_CHARS`` מתעדת לקוח
#: שמקצר **תיאורי פרמטרים** לכ-120 תווים בשורת סיכום. המחרוזת כאן ארוכה
#: בהרבה, וסעיף הבקטיקים יושב הרחק אחרי התו ה-120 — כלומר אצל אותו לקוח
#: הוא אינו מגיע. ההעברה מוציאה את הטקסט מתקציב **תיאור הכלי**, ולא
#: מכל חיתוך שקיים בעולם. מכאן גם סדר המשפטים: מה שקריטי ראשון, כי אצל
#: לקוח שחותך רק הוא מגיע.
_SECTION_PARAM_DOC = (
    "The heading to return. Matching is full equality on the heading text "
    "after normalization (surrounding and repeated whitespace, dash "
    "variants, case) — a substring of a heading matches nothing. "
    "Two things surprise callers, so they are spelled out here. "
    "(1) IDENTIFIERS: when the query is itself an identifier — one to "
    "three letters followed by one to three digits, with an optional "
    "trailing dot, such as K11, K11., U3 or P3 — and full equality found "
    "nothing, the heading that OPENS with that identifier is returned "
    "(the identifier must be followed by a dot, a space, or the end of "
    "the heading). The identifier is parsed, not prefix-matched, so K1 "
    "returns K1 alone and never K10-K15, and a dot that starts a "
    "sub-number is not a boundary either: K11 never returns K11.1, and a "
    "sub-numbered heading is reachable by its full name only. "
    "An identifier that repeats in "
    "the file is ambiguous_section with candidates, like any duplicate "
    "heading — in document order, and cut from the END: at most "
    f"{docs_handlers._CANDIDATES_MAX}, and fewer when the reply would not "
    f"fit {answer_size.OUTPUT_BYTE_BUDGET} bytes as sent; "
    "candidates_truncated: true says either cut happened, so the heading you "
    "want may be missing. Every candidate carries its breadcrumb and "
    "line_range. A heading whose full name repeats in the file is never "
    "returned by that name — asking by it is ambiguous_section again — so "
    "read it by its line_range, or read a parent named in its breadcrumb (a "
    "section includes its subsections by default). A candidate that was cut "
    "is listed in the heading map with its line_range and full heading, "
    "unless the map was cut too; the full heading reaches it only when no "
    "other heading has that name. A query that is not shaped like an "
    "identifier never "
    "takes the identifier path. (2) BACKTICKS: headings are returned as raw "
    "source, so a "
    "heading written with ``literal`` markup needs those backticks in the "
    "query too — section=\"MissingGreenlet\" finds nothing when the "
    "heading reads ``MissingGreenlet``. The same holds on a Markdown page, "
    "where a heading written `K11` or **K11** needs those characters in "
    "the query as well. When a query misses, suggestions "
    "holds a heading that is close to what you typed, whenever the file has "
    "one. ONLY when nothing is close does it instead hold the identifiers "
    f"that DO exist in the file (at most "
    f"{doc_sections.MAX_IDENTIFIER_SUGGESTIONS}; "
    "suggestions_truncated says so when it was cut). So an identifier query "
    "can come back with a heading rather than with identifiers — do not read "
    "the field as always being identifiers. A miss also carries the heading "
    "map (toc), limited by max_depth when that is sent. Every list in a reply — "
    "toc, suggestions, candidates — is cut "
    f"from the end so the reply fits {answer_size.OUTPUT_BYTE_BUDGET} bytes "
    "as sent; a miss gives up the map before the suggestions. So "
    "toc_truncated, suggestions_truncated and candidates_truncated each have "
    "two causes: the list reached its cap, or was cut earlier to fit that "
    "budget. A reply that does not fit even with every "
    "list empty is answer_too_large, with bytes and max. A section longer than "
    f"{docs_handlers.MAX_SECTION_CHARS} characters is refused as "
    "section_too_long, with max_chars and actual_chars, before any matching. "
    "A stored heading longer than that ceiling is truncated on a character "
    "boundary and flagged title_truncated wherever it appears — the map, the "
    "section, and every candidate, subsection and neighbor; two different "
    "headings that share a prefix past the ceiling then read as the same text, "
    "so asking by it is ambiguous_section. Breadcrumb entries are those map "
    "titles, truncated the same way; to tell whether one is partial, find that "
    "heading in the map, where title_truncated sits on its own record."
)


# תיאור השדה ``description_age_versions``, משותף לשלושת הכלים שמחזירים אותו.
#
# **קבוע אחד ולא שלושה נוסחים**, מאותה סיבה שכל השאר כאן הם קבועים: תיאור
# שדה שנכתב שלוש פעמים נערך פעם אחת, ואז שני הכלים האחרים מבטיחים משהו
# אחר מהשלישי על אותו מספר בדיוק.
#
# **הנוסח נזהר משתי טעויות הפוכות.** האחת היא לקרוא לגיל גבוה "תיאור
# שגוי" — הוא אינו: עשר עריכות של שורת קוד לא הופכות תיאור לשגוי, ועריכה
# אחת גדולה כן יכולה, ולכן זה רמז לבדוק ולא פסק דין. השנייה היא לקרוא
# ל-``null`` "עדכני". הוא אומר "לא ידוע".
_DESCRIPTION_AGE_DOC = (
    " Files carry description_age_versions: how many versions the file has "
    "moved since its description was last set. 0 means it was set on the "
    "current version, null means unknown, and the field is absent when the "
    "file has no description. Read a high number as a hint to check, not as "
    "a verdict: ten small edits do not make a description wrong, one large "
    "edit can. It subtracts version numbers, so versions that went to the "
    "recycle bin inflate it a little. Refresh a stale description with "
    "codekeeper_update_file_description."
)


# ``content_sha256`` בתיאורי הכלים שמחזירים קובץ שמור בודד.
#
# **הנוסחה היא קבוע אחד, כי היא החוזה**: סוכן מריץ בדיוק את השורה הזו על העותק
# שלו ומשווה. ``_content_sha256`` ב-``backend.py`` מחשב את אותו דבר, וטסט מריץ את
# השורה מכאן ואת הפונקציה משם על אותו טקסט — כך שתיאור שיבטיח נוסחה אחרת ייפול.
#
# **ב-get_file המשפט קצר במכוון**, כי כל תו בתיאור הכלי מתחרה על התקרה ש-
# ``_TOOL_DESCRIPTION_MAX_CHARS`` אוכף (``tests/test_mcp_server_build.py``). מה שנשאר
# הוא מה שסוכן חייב כדי להשוות נכון: מה מגובב (בתים מדויקים, הגרסה כולה), שזה
# נכון בכל מצב ולא רק לחלק שחזר, ואיך לחשב. ההסבר המלא ב-``docs/mcp-server-state.rst``
# (``mcp-content-sha256``).
_CONTENT_SHA256_CHECK = 'hashlib.sha256(text.encode("utf-8")).hexdigest()'

_GET_FILE_SHA256_DOC = (
    " file.content_sha256 is the SHA-256 hex of the exact UTF-8 bytes of the "
    "whole stored version, in every mode (not of the part returned): "
    + _CONTENT_SHA256_CHECK
    + "."
)

# כלי הכתיבה חולקים משפט אחד: ה-hash הוא של מה שנקרא **חזרה** מהאחסון,
# ו-``stored_as_sent`` (``handlers.STORED_AS_SENT``) משווה אותו למה שהכלי התכוון לשמור.
# המשפט מגדיר את שלושת הערכים, ולא רק את שני החריגים: השם אומר מה פירוש ``true``, אבל
# ``false`` בלי הגדרה הוא בדיוק מה שנקרא הפוך בשם הקודם (ההערה מעל הקבוע). המשפט האחרון הוא
# הגבול של הבדיקה, ועם השם הנוכחי הוא חשוב יותר ולא פחות — "as sent" הוא מה שהכלי קיבל:
# ה-SDK ממיר ארגומנטים לפני שגוף הכלי רץ, ולכן שינוי שקרה בדרך אל הכלי אינו נראה בה.
# **שתי בדיקות רואות אותו**, והמשפט נוקב בשתיהן: hash שהסוכן חישב בעצמו, ו-``expected_unicode_escapes`` — שהיה גם היחיד שרואה escape של
# יוניקוד שהומר, כי קובץ מקומי שנכתב באותו לקוח עבר אותה המרה, וה-hash שלו מסכים עם
# זה שנשמר (ההערה מעל ``UNICODE_ESCAPE_RE`` ב-``handlers.py``). עד #3692 המשפט נגמר ב-
# "the only check of what reached the tool", וזה כבר לא נכון בשום כלי שנושא אותו: כל
# כלי שכותב קובץ או גוף של פתק נושא את השער (``handlers.UNICODE_ESCAPES_COUNTED``). וזה
# גם **הגילוי** של הפרמטר, לסוכן שקורא רק את תיאור הכלי. ``codekeeper_comment_note``
# נושא את המשפט הזה בלי הפתיח על ``content_sha256`` — ה-hash שלו הוא ``comment.body_sha256``.
# קצר בכוונה, וגם ``_WRITE_SHA256_DOC`` שמתחת: ``codekeeper_multi_edit_file`` יושב קרוב לתקרת
# תיאור כלי (``_TOOL_DESCRIPTION_MAX_CHARS`` ב-``tests/test_mcp_server_build.py``), ולכן המשפט
# שמגדיר את שלושת הערכים לא ארוך מהמשפט שקדם לו והגדיר רק שניים.
_WRITE_HASH_SCOPE_DOC = (
    "That covers only tool-to-storage; what reached the tool is checked by your own hash "
    "and by expected_unicode_escapes."
)
_WRITE_SHA256_DOC = (
    " file.content_sha256 is the SHA-256 hex of the exact UTF-8 bytes of the "
    "version as read back from storage: " + _CONTENT_SHA256_CHECK + ". "
    f"{handlers.STORED_AS_SENT} is true if that is what this tool meant to save, false if not "
    "(content_diff says where), null if it could not be read back (file then carries no "
    "hash). " + _WRITE_HASH_SCOPE_DOC
)

# אותו חוזה בכלי הפתקים (``_note_write_answer`` ב-``backend.py``): משפט אחד לכל כלי
# שכותב גוף של פתק, ומשפט אחד ל-``codekeeper_get_note``. התשובה בלי הגוף, כמו ``file`` בקבצים —
# הגוף נקרא ב-``codekeeper_get_note`` (החריג, ``codekeeper_note_view_save``, אינו נושא את המשפט). ה-hash הוא של מה שנשמר:
# בעדכון — מהמסמך שהכתיבה עצמה החזירה; ביצירה — מקריאה חוזרת לפי ה-``_id``, ולכן
# רק שם יש ``null``. ההסבר המלא ב-``docs/mcp-server-state.rst`` (``mcp-content-sha256``).
_NOTE_WRITE_SHA256_DOC = (
    " The answer carries the note without its body (codekeeper_get_note reads it)."
    " note.content_sha256 is the SHA-256 hex of the exact UTF-8 bytes of the body as "
    "stored: " + _CONTENT_SHA256_CHECK + ". When the call wrote a body, "
    f"{handlers.STORED_AS_SENT} is true if the stored body is what this tool meant to save, "
    "false if not (content_diff says where), null if a new note could not be read back "
    "(note then carries only its id). " + _WRITE_HASH_SCOPE_DOC
)
_GET_NOTE_SHA256_DOC = (
    " note.content_sha256 is the SHA-256 hex of the exact UTF-8 bytes of content: "
    + _CONTENT_SHA256_CHECK + "."
)

# -- שרשורי תגובות על פתקים (``note_threads``) ------------------------------------
#
# תיאורי הפרמטרים של ``codekeeper_get_note`` (``part``, ``thread_id``) ושל
# ``codekeeper_comment_note``. ברמת המודול ולא בתוך ``build_mcp``: ההערות בחתימה מוערכות
# מול המשתנים הגלובליים (ראו ``_param_docs``). המספרים נגזרים מהקבועים שאוכפים אותם —
# ``note_threads`` ו-``handlers`` — ולא מוקלדים, כדי שתיאור לא ינקוב בתקרה שהשתנתה.
_NOTE_PART_PARAM_DOC = (
    '"all" (the default) returns the note and then its comment threads: each open thread with '
    f"its latest {handlers.NOTE_THREAD_DEFAULT_TAIL} comments (earlier_comments counts the "
    'rest), each resolved thread as one collapsed line. "threads" returns every thread in '
    "full, resolved ones included, without the note body — for a long note you already read. "
    "The user can edit their own comments and delete any comment: an edited comment carries "
    "edited_at, and a comment deleted while it was the only one in its thread stays in its "
    "place as {id, created_at, deleted_at}, with no author and no body."
)
_GET_NOTE_THREAD_ID_PARAM_DOC = (
    'Only with part="threads": just this thread (an id from threads[].id), in full.'
)
_WORKING_ON_PARAM_DOC = (
    "The task you are working on right now, in one short sentence — not the conversation's "
    "title and not a summary of the session. Required on every call, also when closing a "
    f"thread without a body; up to {note_threads.MAX_WORKING_ON_CHARS} characters. It is saved "
    "with this comment (or with the close) and shown next to your name."
)
_COMMENT_BODY_PARAM_DOC = (
    f"The comment, up to {note_threads.MAX_COMMENT_CHARS} characters, saved exactly as sent. "
    "Required to start or answer a thread; with resolve=true it is optional — a closing summary."
)
_COMMENT_THREAD_ID_PARAM_DOC = (
    "The thread to answer, or with resolve=true to close — an id from codekeeper_get_note's "
    "threads. Omit it to start a new thread on the note."
)
_RESOLVE_PARAM_DOC = "true closes the thread given in thread_id; body then becomes optional."

# -- תזכורת לפתק (``note_reminder_store``, ``mcp_server/reminder_time.py``) ----------------------
#
# תיאורי הפרמטרים של ``codekeeper_set_note_reminder``. **הדבר החשוב ראשון בכל אחד** — יש לקוח שמציג
# רק את תחילת התיאור — והמספרים נגזרים מהקבועים שאוכפים אותם, ולא מוקלדים. מה שהתיאורים חייבים
# ללמד, כי מזה נגזרות הטעויות השקטות: לא לנחש אזור זמן; בדיוק דרך אחת.
_REMINDER_IN_MINUTES_DOC = (
    "Minutes from now — use this when you do not know the user's time zone; the server counts from "
    f"its own clock. A whole number, {reminder_time.MIN_IN_MINUTES} to {reminder_time.MAX_IN_MINUTES:,} "
    f"({reminder_time.REMINDER_MAX_DAYS} days). Not together with local_time."
)
_REMINDER_LOCAL_TIME_DOC = (
    f"The user's wall-clock time, exactly {reminder_time.LOCAL_TIME_FORMAT}, with no offset and no Z; "
    "requires time_zone. The server converts it to UTC, daylight saving time included. Not together "
    "with in_minutes."
)
_REMINDER_TIME_ZONE_DOC = (
    'The user\'s IANA time zone, such as "Asia/Jerusalem" — never a guess: if you do not know it, ask '
    "the user or use in_minutes. Required with local_time; with in_minutes it only adds local_time to "
    "the answer. There is no default zone."
)
_REOPEN_PARAM_DOC = (
    "Answering a resolved thread reopens it (true, the default); false answers it and leaves "
    "it resolved."
)


# תיאור הפרמטר ``blocks_on_user`` של ``codekeeper_comment_note`` — "עצר ומחכה לך". **נפתח במתי לסמן**, כי לפיו סוכן
# מחליט, ולקוח שמקצר תיאורי פרמטרים מציג רק את תחילתם; והוא אומר במפורש "לא על כל תגובה" — תיאור הפרמטר הוא הדבר
# היחיד שכל סוכן קורא, וסימון של כל תגובה היה הופך את הדפיקה לרעש. שמות הסירובים נשתלים מהקוד שמחזיר אותם
# (``note_threads.blocks_on_user_error``), וההתנהגות — ``handlers.comment_note``.
def _build_blocks_on_user_doc() -> str:
    with_resolve = note_threads.blocks_on_user_error(resolve=True, reopen=True)
    with_reopen_false = note_threads.blocks_on_user_error(resolve=False, reopen=False)
    return (
        "Set true ONLY when your work has stopped and cannot continue until the user answers this "
        "comment — a question whose answer you need before going on, an approval you are waiting for. "
        "Not on every comment, and not on a comment that only reports or informs: those are shown as "
        "waiting for the user anyway. It makes the comment knock gently in the web UI until the user "
        "answers in the thread, and the push notification says you stopped and are waiting. Allowed "
        "only with body, on a new thread or a reply: with resolve=true it is refused ("
        + str(with_resolve["error"]) + "), and so is reopen=false (" + str(with_reopen_false["error"])
        + "), because a thread left closed cannot wait for an answer. A note in the archive cannot "
        "take it (note_archived), and nothing of that call is written. The knocking stops by itself "
        "when the user answers, when the thread is resolved, or when a later comment of yours without "
        "it becomes the last one. The comment in the answer, and in codekeeper_get_note, then carries "
        "blocks_on_user: true."
    )


_BLOCKS_ON_USER_PARAM_DOC = _build_blocks_on_user_doc()

# השער האופטימי של כלי העריכה (``expected_content_sha256``) — **משפט אחד בתיאור הכלי
# ותיאור אחד לפרמטר, משותפים ל-``codekeeper_edit_file``, ל-``codekeeper_append_file``
# ול-``codekeeper_multi_edit_file``**, מאותו נימוק שמאחורי ``_WRITE_SHA256_DOC``: שלושה
# נוסחים לאותו שער היו נסחפים זה מזה. המשפט בתיאור הכלי הוא הגילוי — בלעדיו סוכן לא
# יפתח את סכמת הפרמטרים כדי למצוא אותו — והפירוט בתיאור הפרמטר, שהמשפט הראשון שלו
# נושא את הכלל כי לקוח שמקצר תיאור פרמטר לכ-120 תווים רואה רק את ההתחלה. המנגנון
# ומה הוא אינו סוגר — מעל ``_invalid_expected_sha256`` ב-``handlers.py``.
_EXPECTED_SHA256_TOOL_DOC = (
    " Pass expected_content_sha256 (the file.content_sha256 you read) to refuse with "
    "conflict, writing nothing, if the file changed since."
)

# העלאה במקום תוכן inline (``PUT /api/agent/upload``, ``mcp_server/uploads.py``) —
# **אותו מבנה של השער שמתחת:** משפט אחד בתיאור הכלי, שהוא הגילוי, והפירוט בתיאור
# הפרמטר, שהמשפט הראשון שלו נושא את הכלל, כי לקוח שמקצר תיאור פרמטר לכ-120 תווים
# רואה רק את ההתחלה. שני כלים, נוסח אחד — פרט לשם הפרמטר שההעלאה באה במקומו, ולמה
# שה-hash של ההעלאה מוכיח אחרי הכתיבה, שאינו אותו דבר בשניהם (שני הקבועים שמתחת).
_UPLOAD_ID_TOOL_DOC = (
    " Content that already exists as a file in your environment can go by upload_id "
    "instead, without reading it into your context first."
)

# מה ה-``content_sha256`` שבתשובת ההעלאה אומר אחרי הכתיבה — **לכל כלי בנפרד**. בשמירה
# הקובץ הוא ההעלאה, ולכן ``file.content_sha256`` שווה לו. בהוספה ``file.content_sha256``
# הוא של הקובץ כולו אחרי ההוספה, ומה שמראה שהטקסט נכנס בשלמותו הוא
# ``stored_as_sent: true``: הוא משווה את הטקסט שנשלף מההעלאה למה שנכתב, אחרי
# ש-``_load_upload`` ב-``handlers.py`` וידא שמה שנשלף הוא מה שהגיע. בגרסה הראשונה
# (#3502) המשפט היה משותף והבטיח את הראשון גם בהוספה — וסוכן שבודק לפיו היה מסיק
# שההוספה נכשלה, מעלה שוב, ומוסיף את הטקסט פעמיים. כל אחד מהמשפטים נבדק מול מה שהכלי
# מחזיר: ``test_what_the_upload_id_description_says_about_the_hash_is_what_the_tool_returns``.
_UPLOAD_HASH_AFTER_SAVE = "and content_sha256, which file.content_sha256 matches after the save."
_UPLOAD_HASH_AFTER_APPEND = (
    "and content_sha256 of the uploaded text. After the append file.content_sha256 is the hash of "
    f"the whole file; {handlers.STORED_AS_SENT}: true is what shows the text went in whole."
)


def _upload_id_param_doc(instead_of: str, upload_url: str, hash_after_write: str) -> str:
    """תיאור ``upload_id``. נבנה ברישום: הדקות מ-``UPLOAD_TTL_SECONDS``, ה-host מהתצורה.

    ``upload_url`` — :func:`mcp_server.public_url.public_base_for` ואחריו ``UPLOAD_PATH``:
    הכתובת של השירות כשהיא ידועה, ו-``<mcp-host>`` כשלא.

    **בלי רשימת הסירובים, בכוונה.** התיאור נקרא בכל שיחה שבה הכלים נטענים — גם
    ב-Claude.ai, שאינו יכול להעלות בכלל — והסירובים רלוונטיים רק אחרי כשל. ואז כל
    אחד מהם כבר נושא ``hint`` משלו (``_both_sent``, ``_invalid_upload_id`` ו-
    ``_upload_not_found`` ב-``mcp_server/handlers.py``; הטסט
    ``test_every_upload_refusal_carries_a_hint_that_names_the_parameter`` מקבע).
    מה שצריך לדעת **לפני** הקריאה — או זה או זה, חד-פעמי, והתוקף מ-
    ``UPLOAD_TTL_SECONDS`` — כתוב כאן.

    **שם הפרמטר נקרא כשם פרמטר.** ``content`` הוא גם שם עצם, ו-"send the content in
    content" יצא משפט עקום. לכן "the content parameter" — ובמשפט הראשון, שתקרת
    האורך שלו לא משאירה מקום לזה, "text" לתוכן עצמו.

    **ומה ה-hash מוכיח — מכל כלי בנפרד** (``hash_after_write``): ``_UPLOAD_HASH_AFTER_SAVE``
    או ``_UPLOAD_HASH_AFTER_APPEND``, והנימוק מעליהם.

    הפקודה, התוקף ופתיח הנסיגה הם החלקים של :func:`_upload_command`,
    :data:`_UPLOAD_REPLY_DOC` ו-:data:`_WITHOUT_UPLOAD_DOC`, שגם
    :func:`_edits_upload_id_param_doc` נבנה מהם.
    """
    return (
        f"Instead of {instead_of}, for text already in a file in your environment: "
        "single-use, and the size ceiling still applies. Upload the file "
        f"first: {_upload_command(upload_url, 'report.md')} — {_UPLOAD_REPLY_DOC}, "
        f"{hash_after_write} "
        f"{_WITHOUT_UPLOAD_DOC}use the {instead_of} parameter as usual."
    )


# החלקים שכל תיאור של פרמטר העלאה נבנה מהם — **נוסח אחד, ולא עותק לכל כלי**
# (``prose-restates-code-fact`` ב-amir-bug-patterns): הפקודה, מה התשובה נושאת ולכמה
# זמן, ומי אינו יכול להעלות. ``upload_id`` של ``codekeeper_save_file`` ושל
# ``codekeeper_append_file`` ו-``edits_upload_id`` של ``codekeeper_multi_edit_file``
# שונים במה שעולה ובמה שעושים בלי העלאה — לא באיך מעלים.
def _upload_command(upload_url: str, file_name: str) -> str:
    """פקודת ההעלאה — רק שם הקובץ המקומי משתנה בין התיאורים.

    הכתובת עוברת :func:`_shell_word`, מהנימוק שכתוב שם. ``-T`` שולח את הקובץ כבתים,
    בלי שהמעטפת או המודל נוגעים בתוכן שלו.
    """
    return (
        f'curl -sS -T {file_name} -H "Authorization: Bearer $CODEKEEPER_PAT" '
        f"{_shell_word(upload_url)}"
    )


#: מה תשובת ההעלאה נושאת, ולכמה זמן. הדקות מ-``UPLOAD_TTL_SECONDS``, לא מוקלדות.
_UPLOAD_REPLY_DOC = f"the reply carries upload_id, valid for {UPLOAD_TTL_SECONDS // 60} minutes"

#: פתיח המשפט האחרון של כל תיאור העלאה: מי אינו יכול להעלות. ההמשך — מה עושים
#: במקום — שונה בין הכלים, ולכן אינו כאן.
_WITHOUT_UPLOAD_DOC = "Without bash, network access or CODEKEEPER_PAT (Claude.ai, for one), "


def _edits_upload_id_param_doc(upload_url: str) -> str:
    """תיאור ``edits_upload_id`` של ``codekeeper_multi_edit_file``. נבנה ברישום, כמו ``upload_id``.

    **המשפט הראשון נושא את הכלל** — במקום ``edits``, למה, וחד-פעמי — כי לקוח שמקצר
    תיאור פרמטר לכ-120 תווים רואה רק אותו.

    **ואחריו מה שבלעדיו התוצאה דטרמיניסטית ושגויה:** הקובץ הוא JSON, והשרת מפענח
    אותו פעם אחת (``_edits_from_upload`` ב-``mcp_server/handlers.py``). ההעלאה מסירה
    את אי-הוודאות של התעבורה, ולא את ה-escape של JSON עצמו: לוכסן שנועד להיות טקסט
    נכתב בקובץ כשני לוכסנים. הדוגמה נקובה בשתי הצורות, כי ההבדל ביניהן הוא כל העניין.

    **בלי הבטחת hash, בכוונה.** ה-``content_sha256`` שבתשובת ההעלאה הוא של קובץ
    הזוגות, לא של הקובץ שנערך — ומשפט בנוסח של ``_UPLOAD_HASH_AFTER_SAVE`` היה חוזר
    כאן על הטעות של #3502 בפעם השלישית. התיאור אומר מה ה-hash הזה **אינו**, ו-
    ``tests/test_mcp_uploads.py`` בודק זאת מול מה שהכלי מחזיר.

    **והנסיגה אינה "use the edits parameter as usual", ואינה כלי אחד לכל טקסט:** מי
    שצריך את הפרמטר הזה צריך אותו כי ``edits`` אינו מעביר את המחרוזות שלו בבטחה, ומה
    שהוא עושה בלי העלאה תלוי **בטקסט**. לוכסן שאינו escape של יוניקוד הולך ל-
    ``codekeeper_edit_file``, ששם המחרוזות הן פרמטרים ברמה העליונה ומגיעות כמו שנשלחו.
    escape של יוניקוד שנועד להיות טקסט הולך לשם עם ``expected_unicode_escapes``, השער
    שמסרב לפני הכתיבה — ההערה מעל ``_OTHER_BACKSLASHES_DOC``, שממנה נבנה גם תיאור
    ``new_string`` של ``codekeeper_edit_file``.

    **צורת הזוג נשתלת מ-``handlers.EDIT_PAIR_SHAPE``**, שנגזרת מהמודל, ואינה מוקלדת כאן.

    **ה-escape נכתב כאן במילים** ("one backslash and u200F"), ולא כ-escape: תיאור
    שנושא escape עלול להגיע לסוכן כתו.

    **ובלי רשימת הסירובים**, מהנימוק של :func:`_upload_id_param_doc`: כל אחד מהם נושא
    ``hint`` שנוקב ב-``edits_upload_id`` בשמו (``_EDITS_UPLOAD`` ב-``handlers.py``).
    """
    return (
        "Instead of edits, for edits whose strings hold backslashes meant as text: "
        f"single-use. The file is JSON, one array of the same {handlers.EDIT_PAIR_SHAPE} "
        "objects, and is decoded exactly once, so in the file a backslash "
        "meant as text is written as two backslashes: two backslashes and u200F there are "
        "the six characters of text, and one backslash and u200F is the character itself. "
        "Write the file with your own file tools, "
        f"then upload it: {_upload_command(upload_url, 'edits.json')} — {_UPLOAD_REPLY_DOC}; "
        "its content_sha256 is the hash of this JSON file, not of the edited file. "
        f"{_WITHOUT_UPLOAD_DOC}{_OTHER_BACKSLASHES_DOC} go by codekeeper_edit_file. "
        f"{_UNICODE_ESCAPE_AS_TEXT_DOC[0].upper()}{_UNICODE_ESCAPE_AS_TEXT_DOC[1:]} "
        f"{_UNICODE_ESCAPE_HAZARD_DOC}, so write it with codekeeper_edit_file and pass "
        f"expected_unicode_escapes: {_UNICODE_ESCAPE_GATE_DOC}."
    )


# לוכסן שנועד להיות טקסט — **החלוקה היא לפי הטקסט, לא לפי הלקוח**: סוכן רואה את הטקסט
# שלו, ואינו יודע דרך איזה לקוח הוא עובד. שני סוגים, ולכל אחד דין אחר:
#
# * **לוכסן שאינו escape של יוניקוד** — לוכסן ואחריו ``n`` כשני תווים, ביטוי רגולרי,
#   נתיב. מגיע לפרמטר מחרוזת ברמה העליונה כמו שנשלח, ולכן ``codekeeper_edit_file``,
#   בלי תנאי.
# * **escape של יוניקוד שנועד להיות טקסט** — לוכסן, ``u`` וארבע ספרות הקס. הוא יכול
#   להפוך לתו **לפני שכלי כלשהו רואה אותו**, בכל ארגומנט, ו-``stored_as_sent`` נשאר
#   ``true`` גם אז: הוא משווה את מה שהכלי קיבל למה שנשמר. נמדד באפליקציית Claude
#   (13–14.11.2026): כל escape של תו שאינו תו בקרה מפוענח (``u0041``, ``u00E9``,
#   ``u05D0``, ``u200B``, ``u200F``); ``u0009``, ``u000A``, לוכסן ואחריו ``n`` ושני
#   לוכסנים — לא. ונמדד בסשן Claude Code (14.11.2026) שזה **משתנה מקריאה לקריאה**:
#   אותה מחרוזת הגיעה פעם כששת התווים ופעם כתו, והתו כבר יושב בקלט של הקריאה כפי
#   שהוא נרשם בתמליל הסשן — כלומר ההמרה קורית כשהקריאה נכתבת, לא בתעבורה ולא בשרת.
#   רק קובץ בטוח: בקובץ ה-JSON הטקסט נכתב בשני לוכסנים, והצורה הזו הגיעה כמו שהיא
#   בכל המדידות.
#
# **הענפים ל-escape של יוניקוד**, בסדר: מי שיכול להעלות קובץ (bash, רשת ו-
# ``CODEKEEPER_PAT``) ← ``edits_upload_id``, בלי לבדוק דבר. מי שלא ← ``codekeeper_edit_file``
# עם ``expected_unicode_escapes``: הסוכן מצהיר כמה escapes כאלה יש ב-``old_string`` וב-
# ``new_string`` יחד, והשרת סופר במה שהגיע ומסרב, בלי לכתוב, כשהסכום אחר
# (``_mismatched_unicode_escapes`` ב-``mcp_server/handlers.py``, ושם גם החוזה: escape שנכתב
# בקריאה נספר כטקסט). סורב ← ניסיון אחד נוסף, כי ההמרה משתנה מקריאה לקריאה; סורב שוב ←
# לומר למשתמש.
#
# **ולמה לא בדיקה מקדימה** — עד #3691 הענף השני היה קריאה אחת בלי כתיבה, ``query`` של
# ``codekeeper_get_file`` שמוחזר כפי שהגיע. היא מודדת את הקריאה **ההיא**, ובמקום שבו
# ההמרה משתנה מקריאה לקריאה אינה אומרת דבר על קריאת הכתיבה שאחריה. השער בודק את
# הקריאה שכותבת, ברגע שהיא מגיעה.
#
# **בתיאורים עצמם ה-escape נכתב במילים, לא כ-escape** — תיאור שנושא escape עלול להגיע
# לסוכן כתו, בדיוק מאותה סיבה. ``tests/test_mcp_server_build.py`` מקבע שאין escape כזה
# בשום תיאור של כלי או של פרמטר.
#
# **נוסח אחד, בכמה מקומות** (``prose-restates-code-fact``): תיאור ``new_string`` של
# ``codekeeper_edit_file`` והנסיגה של ``edits_upload_id`` נבנים מאותם קבועים; המילים
# שמתארות את התבנית ומשפט הכלל של השער באים מ-``handlers`` (``UNICODE_ESCAPE_IN_WORDS``,
# ``EXPECTED_UNICODE_ESCAPES_RULE``), שם יושבת גם התבנית עצמה.
_OTHER_BACKSLASHES_DOC = (
    "backslashes that are not a Unicode escape (a backslash and n as two characters, a "
    "regex, a path)"
)
_UNICODE_ESCAPE_AS_TEXT_DOC = (
    f"a Unicode escape meant as text ({handlers.UNICODE_ESCAPE_IN_WORDS})"
)
_UNICODE_ESCAPE_HAZARD_DOC = (
    "can be turned into the character before any tool sees it, in any argument"
)
#: מה השער עושה, במשפט אחד — בתיאור ``new_string`` ובנסיגה של ``edits_upload_id``.
_UNICODE_ESCAPE_GATE_DOC = (
    "the tool then refuses, writing nothing, when the escapes did not arrive as text"
)
#: מי שיכול להעלות קובץ — ההיפוך של ``_WITHOUT_UPLOAD_DOC``, באותן שלוש דרישות.
_WITH_UPLOAD_DOC = "With bash, network access and CODEKEEPER_PAT, "

#: תיאור ``new_string`` של ``codekeeper_edit_file``. המשפט הראשון נושא את הכלל, כי לקוח
#: שמקצר תיאור פרמטר לכ-120 תווים רואה רק אותו; הענפים אחריו.
_NEW_STRING_PARAM_DOC = (
    "The replacement, saved as it reached the tool; a Unicode escape meant as text may not "
    f"reach it as text. {_OTHER_BACKSLASHES_DOC[0].upper()}{_OTHER_BACKSLASHES_DOC[1:]} "
    f"arrive as sent. But {_UNICODE_ESCAPE_AS_TEXT_DOC} {_UNICODE_ESCAPE_HAZARD_DOC} — "
    f"old_string too — and {handlers.STORED_AS_SENT} stays true even then: it compares what "
    f"the tool received. {_WITH_UPLOAD_DOC}send the edit by edits_upload_id of "
    "codekeeper_multi_edit_file instead: only a file is safe in every client. Without "
    f"them, pass expected_unicode_escapes: {_UNICODE_ESCAPE_GATE_DOC}."
)

#: תיאור ``expected_unicode_escapes`` של ``codekeeper_edit_file``. המשפט הראשון הוא
#: ``handlers.EXPECTED_UNICODE_ESCAPES_RULE`` — אותו משפט שהשדה של הזוג נושא בסכימה של
#: ``edits``. הקודים נשתלים מהקבועים שהגוף מחזיר, ולא מוקלדים.
#:
#: **החוזה כתוב כאן, כי הוא מה שהופך סכום אחד לשער:** escape שנכתב בקריאה נספר כטקסט, ומי
#: שרוצה את התו עצמו שולח את התו. בלי החוזה סכום אינו רואה מחרוזת אחת שאיבדה escape
#: ושנייה ש"הרוויחה" אחד — ההערה מעל ``UNICODE_ESCAPE_RE`` ב-``handlers.py``. שמות שני
#: השדות שבסירוב מוקלדים כאן, ו-``tests/test_mcp_multi_edit.py`` משווה אותם למה שהסירוב נושא.
#:
#: **משפט החוזה הוא קבוע משלו**, כי הוא כתוב גם בתיאור ``edits``: זוג של
#: ``codekeeper_multi_edit_file`` נושא את אותה הצהרה, ומי שקורא רק את הכלי ההוא צריך לפגוש
#: את החוזה שם, ולא רק בהפניה "exactly as in codekeeper_edit_file".
#:
#: **כאן ההסבר המלא, ובמקום אחד** (#3692): תיאור הפרמטר בשמונת כלי הכתיבה האחרים נושא את
#: הכלל, מה קורה כשהמספר אחר, והפניה לכאן (:func:`_expected_unicode_escapes_param_doc`).
#: ``tools/list`` נטען לכל סוכן בכל סשן, ושמונה עותקים של ההסבר הם שמונה מקומות לסנכרן.
#: ותנאי הזוגיות — ``handlers.DOUBLED_BACKSLASH_IN_WORDS`` — כתוב כאן וב-``hint`` של כל סירוב.
_ESCAPE_COUNTS_AS_TEXT_DOC = (
    "An escape written in the call counts as text: to match or to write the character "
    "itself, send the character, not its escape"
)
_EXPECTED_UNICODE_ESCAPES_PARAM_DOC = (
    f"{handlers.EXPECTED_UNICODE_ESCAPES_RULE}. A Unicode escape meant as text is "
    f"{handlers.UNICODE_ESCAPE_IN_WORDS}: count every such sequence in old_string and in "
    "new_string, and the tool counts them in both as they arrived. "
    f"{handlers.DOUBLED_BACKSLASH_IN_WORDS}. "
    f"{_ESCAPE_COUNTS_AS_TEXT_DOC}. The reason: a total cannot see one string that lost an "
    "escape and "
    "another that gained one, and that happens only when an escape is written to get a "
    "character. A client can turn such an escape into its character before the tool sees "
    f"it, and {handlers.STORED_AS_SENT} stays true even then: it compares what the tool "
    "received. A "
    f"different total is refused as {handlers.UNICODE_ESCAPES_MISMATCH}, before the file is "
    "read, with expected, received, and received_in_old_string and received_in_new_string "
    "to show which string changed (numbers only). If the number is right, send the same "
    "call once more: the conversion can differ from call to call. Refused again: tell the "
    "user that this text cannot be written from this client. 0 is a count like any other: "
    "it refuses when an escape arrived. A value that is not a whole number of 0 or more is "
    f"refused as {handlers.EXPECTED_UNICODE_ESCAPES_INVALID}. Omitted: no check."
)


def _expected_unicode_escapes_param_doc(tool: str, *, upload: bool = False, optional_text: bool = False) -> str:
    """תיאור ``expected_unicode_escapes`` בכלי כתיבה שאינו ``codekeeper_edit_file`` (#3692).

    **הכלל, מה קורה כשהמספר אחר, והפניה** — ההסבר המלא נשאר במקום אחד, בתיאור הפרמטר של
    ``codekeeper_edit_file`` (ההערה מעל ``_EXPECTED_UNICODE_ESCAPES_PARAM_DOC``). המשפט הראשון
    נבנה **משמות המחרוזות שהכלי סופר** (``handlers.UNICODE_ESCAPES_COUNTED``, דרך
    ``handlers.expected_unicode_escapes_rule``), כי לקוח שמקצר תיאור פרמטר רואה רק אותו.
    שמות השדות שבסירוב מ-``handlers.unicode_escapes_mismatch_keys``, והקודים מהקבועים שהגוף
    מחזיר — שום דבר מהם אינו מוקלד כאן. ``invalid_expected_unicode_escapes`` אינו נקוב כאן,
    בכוונה: דרך MCP רק מספר שלילי מגיע אליו, והסירוב נושא ``hint`` משלו; התיאור המלא נוקב בו.

    ``upload`` — הכלי מקבל ``upload_id``, והטקסט שבו הוא שנספר; סירוב משאיר את ההעלאה.
    ``optional_text`` — המחרוזת שנספרת יכולה לא להישלח (``null`` בסכימה), ואז הצהרה בלעדיה
    נענית בקוד משלה. ``test_the_declaration_in_every_write_tool_is_described_from_what_it_counts``
    ב-``tests/test_mcp_multi_edit.py`` גוזר את שני התנאים מהסכימה ומשווה.
    """
    names = handlers.UNICODE_ESCAPES_COUNTED[tool]
    fields = handlers.unicode_escapes_mismatch_keys(names)
    numbers = f"{', '.join(fields[:-1])} and {fields[-1]}"
    upload_doc = (
        "With upload_id, the uploaded text is what is counted, and a refusal leaves the upload "
        "unused. "
        if upload
        else ""
    )
    without_doc = (
        f"Sent without {names[0]}, it is refused as "
        f"{handlers.EXPECTED_UNICODE_ESCAPES_WITHOUT_TEXT.format(names[0])}. "
        if optional_text
        else ""
    )
    return (
        f"{handlers.expected_unicode_escapes_rule(names)}. A Unicode escape meant as text is "
        f"{handlers.UNICODE_ESCAPE_IN_WORDS}, counted as it reached the tool; one written in "
        f"the call counts as text. A different {'total' if len(names) > 1 else 'number'} is "
        f"refused as {handlers.UNICODE_ESCAPES_MISMATCH}, before anything is written, with "
        f"{numbers} (numbers only). {upload_doc}{without_doc}Omitted: no check. Why, and what "
        "to do after a refusal: expected_unicode_escapes of codekeeper_edit_file."
    )


# תיאורי ``expected_unicode_escapes`` של שמונת כלי הכתיבה — ברמת המודול ולא בתוך ``build_mcp``:
# ההערות בחתימה מוערכות מול המשתנים הגלובליים (ראו ``_param_docs``).
_SAVE_ESCAPES_DOC = _expected_unicode_escapes_param_doc("codekeeper_save_file", upload=True)
_APPEND_ESCAPES_DOC = _expected_unicode_escapes_param_doc("codekeeper_append_file", upload=True)
_CREATE_NOTE_ESCAPES_DOC = _expected_unicode_escapes_param_doc("codekeeper_create_note")
_CREATE_BOARD_NOTE_ESCAPES_DOC = _expected_unicode_escapes_param_doc("codekeeper_create_board_note")
_CREATE_REPO_NOTE_ESCAPES_DOC = _expected_unicode_escapes_param_doc("codekeeper_create_repo_note")
_UPDATE_NOTE_ESCAPES_DOC = _expected_unicode_escapes_param_doc("codekeeper_update_note", optional_text=True)
_NOTE_STR_REPLACE_ESCAPES_DOC = _expected_unicode_escapes_param_doc("codekeeper_note_str_replace")
_COMMENT_ESCAPES_DOC = _expected_unicode_escapes_param_doc("codekeeper_comment_note", optional_text=True)


# הורדה במקום קריאה להקשר (``GET /api/agent/download``, ``mcp_server/downloads.py``) — **אותו
# מבנה של ההעלאה שמעל, עם הבדל אחד:** בתיאור ``codekeeper_get_file`` רק ההפניה, כי הוא
# קרוב לתקרת תיאור כלי (``_TOOL_DESCRIPTION_MAX_CHARS`` ב-``tests/test_mcp_server_build.py``)
# והפקודה אינה נכנסת בה. הפקודה עצמה בתיאור ``file_id`` — שם יושב המזהה שהיא צריכה — ובתיאור
# ``codekeeper_list_versions``, המקור השני של המזהים, שיש בו מקום.
_DOWNLOAD_TOOL_DOC = " To save its bytes to disk, see file_id."


def _shell_word(value: str) -> str:
    """ערך שנכנס לפקודת shell שבתיאור כלי — מצוטט כך ש-bash קורא אותו כמילה אחת, מילולית.

    **הציטוט בנקודת ההרכבה, ולא ולידציה של הכתובת.** הכתובת בפקודות נגזרת מ-``MCP_SERVER_URL``,
    ו-``public_base_for`` (``mcp_server/public_url.py``) בודק שהיא שמישה ושאין בה סוד — לא
    שהיא בטוחה ל-shell, ונתיב כמו ``/$(id)`` עובר אותו. ב-shell יש הפרדה אמיתית בין נתונים
    לקוד — ציטוט — ורשימת תווים אסורים לעולם אינה שלמה (U3 סעיף 8 ב-amir-bug-patterns).
    ``shlex.quote`` עוטף בגרשיים בודדים כל ערך שיש בו תו שאינו בטוח, ומחליף גרש בודד ב-
    ``'"'"'`` (``Lib/shlex.py``); ערך שכולו תווים בטוחים — כתובת רגילה — חוזר כמו שהוא.
    **גרשיים כפולים אינם מספיקים:** בתוכם bash עדיין מרחיב ``$(...)``, backticks ו-``$``,
    ו-``"`` בכתובת סוגר אותם.
    """
    return shlex.quote(value)


def _download_command(download_url: str, out: str) -> str:
    """פקודת ההורדה, **נוסח אחד לשני התיאורים** — רק שם קובץ היעד משתנה.

    ``-f`` חובה: בלעדיו ``curl -sS`` כותב את גוף ה-404 או ה-401
    (``{"error":"not_found"}``) לתוך קובץ היעד ויוצא בקוד 0, ה-``&&`` ממשיך, ו-``sha256sum``
    מחשב טביעת אצבע של הודעת השגיאה — סוכן שלא משווה בקפידה היה מריץ JSON כאילו היה
    סקריפט. הכתובת עוברת :func:`_shell_word`, כולל ה-``?`` שבה, שבלי ציטוט הוא תבנית של
    ה-shell; ``<id>`` נשאר בתוך הגרשיים, והסוכן מחליף אותו במזהה (ספרות הקס). ``file_id``
    ולא ``file_name``: שם בעברית או עם רווח נשבר כשהוא מוקלד ישירות בכתובת, ו-``file_id``
    ממילא מגיע מ-``codekeeper_get_file`` או מ-``codekeeper_list_versions``.
    """
    return (
        f'curl -fsS -H "Authorization: Bearer $CODEKEEPER_PAT" -o {out} '
        f"{_shell_word(f'{download_url}?file_id=<id>')} && sha256sum {out}"
    )


def _file_id_param_doc(download_url: str) -> str:
    """תיאור ``file_id`` של ``codekeeper_get_file``. נבנה ברישום — ה-host מהתצורה.

    המשפט הראשון אומר מה הפרמטר, כי לקוח שמקצר תיאור פרמטר לכ-120 תווים רואה רק אותו;
    ההפניה מתיאור הכלי (:data:`_DOWNLOAD_TOOL_DOC`) היא שמביאה את הסוכן לקרוא את השאר.
    """
    return (
        "The id of one version: file.id from a reply, or an id from codekeeper_list_versions. "
        # **המשפט על ``is_latest`` כאן ולא בתיאור הכלי**: תיאור הכלי קרוב לתקרה
        # (``_TOOL_DESCRIPTION_MAX_CHARS`` ב-``tests/test_mcp_server_build.py``), והשדה קיים
        # רק בקריאה לפי איידי — כלומר רק למי שכבר מעביר את הפרמטר הזה. אחרי המשפט הראשון,
        # כי לקוח שמקצר תיאור פרמטר רואה רק אותו. ההגדרה: ``_is_latest_field`` ב-``backend.py``.
        "Reading by id returns this version even when a newer one exists, so file.is_latest "
        "says whether it is still the version a read by file_name returns: false means another "
        "version is, so read by file_name for the current content; null means it could not be "
        "determined (the check failed, or two versions share the top number); absent for a "
        "version in the recycle bin. "
        "That version's exact bytes can go straight to a file in your environment, without "
        f"passing through your context: {_download_command(download_url, 'script.py')} — the "
        "hash is the version's file.content_sha256. Without bash, network access or "
        "CODEKEEPER_PAT (Claude.ai, for one), read it here as usual."
    )


def _list_versions_doc(download_url: str) -> str:
    """תיאור ``codekeeper_list_versions``. נבנה ברישום — ה-host מהתצורה.

    בלי hash לכל גרסה: רשימה מחזירה מטא-דאטה בלבד, ו-hash היה מחייב את התוכן של כל
    הגרסאות. ההפניה אומרת לסוכן איך מקבלים hash של גרסה אחת בזול — וזה גם ה-hash
    שהפקודה שבמשפט האחרון משווה אליו.
    """
    return (
        "List all saved versions of a file by file_name (metadata only). No content hash "
        "here: for one version's hash, call codekeeper_get_file with version=N and "
        "lines=[1, 1] — file.content_sha256 covers the whole version while one line comes "
        "back. To save one version's exact bytes to a file in your environment without "
        f"reading them into your context: {_download_command(download_url, 'out.txt')} — the "
        "same hash as that version's file.content_sha256. Without bash or CODEKEEPER_PAT, "
        "read it with codekeeper_get_file."
    )


def _described_at_registration(**docs: str) -> Any:
    """מצמיד ``Field(description=...)`` לפרמטרים של כלי **כשהתיאור נבנה ברישום**.

    ``from __future__ import annotations`` הופך כל הערת טיפוס בקובץ הזה למחרוזת, וה-
    SDK מעריך אותה מול המשתנים **הגלובליים** של המודול (``inspect.signature(func,
    eval_str=True)`` ב-``mcp/server/fastmcp/utilities/func_metadata.py``, mcp 1.28.1).
    תיאור שנבנה מתוך ``build_mcp`` — התקרה מ-``max_code_size()``, ה-host מ-``public_url``
    — יושב במשתנה מקומי שאינו שם, והרישום נופל ב-``InvalidSignature``. ערך שאינו
    מחרוזת עובר את ההערכה כמו שהוא (``inspect.get_annotations``), ולכן הדקורטור
    הזה, שרץ **לפני** ה-``@mcp.tool`` שמעליו, כותב את ההערה כאובייקט.

    הטיפוס נלקח מהחתימה עצמה (``get_type_hints``), ולא מועתק לכאן: החתימה נשארת
    המקור היחיד שלו, והדקורטור רק מוסיף את התיאור. שם שאינו פרמטר — ``KeyError``
    ברישום, ולא תיאור שנעלם בשקט.
    """

    def apply(fn: Any) -> Any:
        hints = get_type_hints(fn, include_extras=True)
        for name, doc in docs.items():
            fn.__annotations__[name] = Annotated[hints[name], Field(description=doc)]
        return fn

    return apply


def _code_param_doc(limit: int) -> str:
    """תיאור ``code`` של ``codekeeper_save_file``. **התקרה מהתצורה שהשירות רץ איתה**
    (``max_code_size()`` ברישום), ולא מספר מוקלד שמתיישן מול ``MAX_CODE_SIZE``.

    **"פצלו ל-``codekeeper_append_file``" אינו חלופה לתוכן ארוך מהתקרה**, ולכן הוא
    אינו כאן כזו: אותה תקרה חלה על הקובץ כולו אחרי ההוספה (``_resave_edited``).
    """
    return (
        f"The file's content, saved exactly as sent. At most {limit:,} characters: the "
        "ceiling this server runs with, for the whole file, so codekeeper_append_file cannot "
        "grow a file past it either. Longer content: split it into several files, or send it "
        "to the bot as a document (kept as a large file, which these tools do not read). "
        "Content that already exists as a file in your environment: send upload_id instead."
    )


def _content_param_doc(limit: int) -> str:
    """תיאור ``content`` של ``codekeeper_append_file`` — אותה תקרה, על התוצאה."""
    return (
        f"The text to add, saved exactly as sent. The whole file after the append must stay "
        f"within {limit:,} characters. Text that already exists as a file in your "
        "environment: send upload_id instead."
    )


# תיאורי ``description`` בשני הכלים שמקבלים אותו מבחוץ (#3489). **התקרה נבנית ברישום מ-
# ``file_description.FILE_DESCRIPTION_MAX_CHARS``**, אותו קבוע ש-``description_length_error``
# אוכף, ולא מוקלדת (``prose-restates-code-fact`` ב-``amir-bug-patterns``): "עד 500" בתיאור
# של כלי שמקבל 5,000
# היה תיעוד שמשקר — ולכן התיאור נכתב רק אחרי שהתקרה נאכפה בשני הכלים. **המשפט הראשון
# נושא את הכלל**, כי לקוח שמקצר תיאור פרמטר לכ-120 תווים רואה רק אותו (האזהרה ליד
# ``_TOOL_DESCRIPTION_MAX_CHARS`` ב-``tests/test_mcp_server_build.py``); "תווים, לא בתים"
# בתוכו, כי עברית היא כפליים בבתים, וזה בדיוק מה שסוכן לא יכול היה לדעת מהסירוב הישן.
# ההמשך שונה בין הכלים, כי מה שקורה לתיאור ארוך שונה: ב-``codekeeper_save_file`` הקובץ
# נשמר בלי התיאור, וב-``codekeeper_update_file_description`` הבקשה כולה נדחית.
def _save_description_param_doc(limit: int) -> str:
    """תיאור ``description`` של ``codekeeper_save_file``."""
    return (
        f"At most {limit:,} characters (characters, not bytes). A longer description is not "
        "saved, but the file still is: the reply says description_saved: false, with "
        "max_chars, actual_chars and a hint to set a shorter one with "
        "codekeeper_update_file_description."
    )


def _update_description_param_doc(limit: int) -> str:
    """תיאור ``description`` של ``codekeeper_update_file_description``.

    החריג ("accepted at any length") נושא את **הסיבה**, באותן מילים של תיאור הכלי ("says
    it still fits") ושל ``docs/mcp-server-state.rst`` ("אישור שהוא עדיין מתאים"): בלעדיה, מי
    שקורא רק את הפרמטר רואה כלל וחריג, ומי שקורא רק את הכלי רואה סימון "נבדק" — ורק
    מי שקורא את שניהם מבין שזה אותו מנגנון. "only" לא נכתב כאן בכוונה: שליחה חוזרת
    חותמת גם ``updated_at`` (``update_file_metadata_in``), ולכן היא לא "רק" סימון.
    """
    return (
        f"At most {limit:,} characters (characters, not bytes). A longer one is refused as "
        "description_too_long, with max_chars and actual_chars, and nothing is written; "
        "resending the text already stored is accepted at any length: that is not a new "
        "description but a check that it still fits. An empty string clears the description."
    )


_EXPECTED_SHA256_PARAM_DOC = (
    "The file.content_sha256 you read last; if the file changed since, the call is "
    "refused with conflict and nothing is written. codekeeper_get_file returns it in "
    "every mode (lines=[1, 1] included). It catches any write to the content, including "
    "one that added no version. conflict carries the current file (version, "
    "content_sha256): re-read, rebuild the edit on the current content, and send it again. "
    "Writes through this server run one at a time, so none of them can land between the "
    "check and the save; a write from the web app or the bot still can. 64 hex digits, "
    "either case; anything else is refused as invalid_expected_content_sha256. Omitted: no "
    "check."
)


def _build_multi_edit_docs() -> tuple[str, str]:
    """התיאור של ``codekeeper_multi_edit_file`` ושל הפרמטר ``edits``, בסדר הזה.

    **בתיאור הכלי רק מה שסוכן חייב לדעת לפני שהוא בוחר בו** — שזו כתיבה אחת
    במקום כמה, בסדר, כולם או כלום, ומה נספר בתשובה. הפירוט — הקודים, שני
    מוני המופעים, סירובי המבנה והתקרה — ב-``edits``, מאותו נימוק שמעל
    ``_OUTLINE_PARAM_DOC``. והמשפט הראשון של ``edits`` נושא את הכלל כולו, כי לקוח
    שמקצר תיאור פרמטר לכ-120 תווים רואה רק אותו. התקרה נשתלת מ-
    ``handlers.MAX_EDIT_PAIRS`` ואינה מוקלדת (``prose-restates-code-fact``).

    **העדפה לחוד, נכונות לחוד.** "כמה עריכות בגרסה אחת — הכלי הזה" הוא משפט העדפה:
    שני המסלולים נכונים, וההבדל הוא מחיר. לוכסן שנועד להיות טקסט אינו העדפה — מסלול
    אחד כותב תוכן שגוי — ולכן הוא משפט משלו, שמנוסח כעובדה ותוצאה: ``edits`` הוא
    רשימה, ומחרוזות בתוכו מפוענחות פעם אחת כשהרשימה הגיעה כמערך ופעמיים כשהגיעה
    כמחרוזת JSON (ההערה מעל ``_edits_from_upload`` ב-``handlers.py``), ולכן לוכסן
    כזה הולך ל-``codekeeper_edit_file``. ל-escape של יוניקוד יש דין משלו, והתיאור
    מפנה אל ``edits_upload_id`` בלי לנקוב במסלול: המסלול תלוי במי שיכול להעלות קובץ,
    והתנאי כתוב שם. החלוקה לפי הטקסט, והענפים, בהערה מעל ``_OTHER_BACKSLASHES_DOC``;
    בתיאור הכלי רק מה שנכנס בתקרה. **צורת הזוג ב-``edits``** נשתלת מ-
    ``handlers.EDIT_PAIR_SHAPE``, שנגזרת מהמודל. **והמשפט השני של ``edits`` — ההוראה
    ואחריה הסיבה:** לשלוח מערך. הוא נכתב אחרי שנמדד שמערך אכן מפוענח פעם אחת
    (``mcp 1.28.1``), ו-``tests/test_mcp_uploads.py`` מקבע את המדידה.
    """
    description = (
        "Apply several exact find-and-replace edits (old_string -> new_string) to ONE "
        "existing file and save them as ONE new non-destructive version, instead of one "
        "codekeeper_edit_file call and one version per edit. The edits run in order, each "
        "on the result of the ones before it, all or nothing: an edit that does not apply "
        "refuses the whole call with its index, and nothing is written. edits_applied "
        "counts edits; replacements counts the replacements made (a replace_all edit that "
        "hit seven places counts seven). The edits parameter has the details. Prefer this "
        "tool for several edits in one version. Backslashes meant as text are not a "
        "preference: a string in edits can be decoded twice, so they go by "
        "codekeeper_edit_file; a Unicode escape meant as text has its own rule — see "
        "edits_upload_id."
        + _EXPECTED_SHA256_TOOL_DOC
        + " Requires write permission."
        + _WRITE_SHA256_DOC
    )
    edits_doc = (
        "Edits applied in order, each to the result of the one before, all or nothing, "
        "saved as one version. Send edits as a JSON array, not as a string that holds "
        "JSON: strings inside a list that arrived as a string are decoded twice. Each is "
        f"{handlers.EDIT_PAIR_SHAPE}, exactly as "
        "in codekeeper_edit_file. An edit that does not apply refuses the whole call with "
        "the code codekeeper_edit_file gives (no_match, ambiguous_match, empty_old_string, "
        "old_and_new_identical, or code_too_large when the text would outgrow the file "
        "size limit, with max) plus index, its 0-based position; nothing is written. "
        "no_match and ambiguous_match also carry occurrences (in the text after the "
        "earlier edits) and occurrences_in_stored_version (in the file as stored): when "
        "they differ, an earlier edit changed what this one looks for. A pair whose "
        "old_string and new_string did not arrive with the number of Unicode escapes its "
        f"expected_unicode_escapes declares is {handlers.UNICODE_ESCAPES_MISMATCH}, with "
        f"index, expected, received and the count in each string. {_ESCAPE_COUNTS_AS_TEXT_DOC}. "
        "A malformed edit (an "
        "unknown key, a missing new_string, a value of the wrong type, a replace_all that "
        "is not a JSON true or false, an expected_unicode_escapes that is not a whole "
        "number of 0 or more) is invalid_edit with index and problems, each with "
        "loc = [index, field]; values are never echoed. An empty list is missing_edits; "
        f"more than {handlers.MAX_EDIT_PAIRS} edits is too_many_edits with max, refused "
        "and not cut."
    )
    return description, edits_doc


_MULTI_EDIT_DESCRIPTION, _EDITS_PARAM_DOC = _build_multi_edit_docs()


# תיאור הפרמטר ``query`` של ``codekeeper_get_file``.
#
# ``lines`` עונה על "תן לי את החלק הזה" ו-``query`` עונה על "איפה בקובץ זה
# יושב" — ולכן שני התיאורים נקראים יחד, והמשפט על השרשור ביניהם הוא העיקר:
# סוכן שקיבל ``line`` בלי לדעת מה לעשות איתו ימשוך שוב את הקובץ המלא, וזה
# בדיוק מה שהפרמטר בא למנוע. הדוגמה נקובה בצורתה המלאה ולא כ"טווח סביבו",
# כי ``line`` הוא מספר בודד ו-``lines`` דורש זוג.
def _build_query_doc() -> str:
    """התיאור שהסוכן קורא על ``query``.

    **פונקציה ולא קבוע, כדי שהקישור לקבועים יהיה בר-הפרכה.** המספרים
    נשתלים מ-``handlers`` ואינם נכתבים כטקסט, ולכן שינוי תקרה אינו יכול
    להשאיר את התיאור מבטיח מספר ישן. הצורה הזו היא מה שמאפשר לבדיקה
    להריץ את הבנייה עם קבועים אחרים ולראות שהטקסט זז — טענת "נשתל" שאי
    אפשר להפריך אינה שונה מטקסט קשיח שבמקרה נכון היום.
    """
    return (
        'Pass query="needle" to get the matching lines INSTEAD of the content, '
        "when you want one field or one rule out of a file and would otherwise "
        "pull the whole thing. The reply carries count, total, truncated and a "
        "results list whose entries have a `line` and a `snippet` — the same "
        "field names codekeeper_search_repo returns, and "
        f"context_lines=N (0-{handlers.QUERY_CONTEXT_LINES_MAX}) "
        "adds context_before / context_after around each hit exactly as it does "
        "there. Each `line` is the anchor for the next call: read around it with "
        "lines=[line - 20, line + 20], or lines=[line, line] for that one line. "
        "Matching is plain case-insensitive substring — no regex, no stemming, no "
        "word boundaries, so a special character is just a character. Zero "
        "matches is a success with an empty results list, never an error. At most "
        f"{handlers.QUERY_RESULTS_DEFAULT} hits come back by default, and "
        f"max_results raises that as far as {handlers.QUERY_RESULTS_MAX}; "
        "truncated tells you matches were left out, and total says how many there "
        "were in the file. Matching runs line by line, so a query containing a "
        "newline is refused as query_multiline instead of reported as zero "
        "matches — search one line, then read around the hit. Passing "
        "query and lines together is refused as query_and_lines — ask where, then "
        "read the range. context_lines and max_results describe how matches are "
        "shown, so passing either one without query is refused as "
        "context_lines_without_query or max_results_without_query."
    )


_QUERY_DOC = _build_query_doc()


# תיאור הפרמטר ``limit`` של ``codekeeper_search_notes``.
#
# **בלי ``le=`` / ``ge=`` ב-``Field``, בכוונה.** תקרה בסכימה הייתה הופכת ``limit`` שמעל
# ``MAX_NOTE_SEARCH_RESULTS`` לסירוב של הסכימה, לפני שהכלי רץ ולפני שה-handler מצמיד —
# בניגוד למה שהתיאור מבטיח. ההצמדה היא המדיניות (``_clamp`` ב-``handlers``), והתיאור הוא המקום היחיד
# שבו הסוכן רואה את הטווח: בסכימה ברירת המחדל היא ``null`` ("לא נשלח").
#
# **מה התיאור אומר, ולמה.** ברירת המחדל והטווח קודם, כי לקוח שמקצר תיאור פרמטר
# רואה רק את ההתחלה (ההערה ליד ``_SECTION_PARAM_DOC``). אחר כך ההד — ``limit``
# בתשובה הוא הערך שנאכף (``backend.search_notes``) — כדי שסוכן ששלח יותר מהתקרה וקיבל
# אותה יידע שבקשתו הוצמדה ולא ינסה שוב עם מספר גדול יותר. הסדר (``updated_at`` יורד)
# אומר אילו פתקים נשארו בחוץ בתשובה חתוכה, ו"אין עמוד הבא" אומר מה עושים אז:
# ``truncated`` הוא עובדה (שורת סנטינל ב-backend), ואין לכלי ``offset`` או סמן.
def _build_search_notes_limit_doc() -> str:
    """התיאור שהסוכן קורא על ``limit``.

    **פונקציה ולא קבוע, מאותו נימוק שמעל** :func:`_build_query_doc`: המספרים נשתלים
    מ-``handlers`` ואינם נכתבים כטקסט, ובדיקה יכולה להריץ את הבנייה עם קבועים אחרים
    ולראות שהטקסט זז.
    """
    return (
        f"How many hits to return. Default {handlers.DEFAULT_NOTE_SEARCH_RESULTS}; a "
        f"value outside {handlers.MIN_NOTE_SEARCH_RESULTS}-"
        f"{handlers.MAX_NOTE_SEARCH_RESULTS} is clamped, not refused, and the reply's "
        "limit is the value applied. Hits come most recently updated first. "
        "truncated=true means more notes matched than came back — the older ones — "
        "and there is no next page: search for a more specific string instead."
    )


_SEARCH_NOTES_LIMIT_DOC = _build_search_notes_limit_doc()


# תיאורי הפרמטרים ``toc`` ו-``section`` של ``codekeeper_get_file``.
#
# **כלל ההתאמה של ``section`` אינו כתוב כאן — יש אליו הפניה** (#3472, YAGNI-002). עד
# #3472 ``_SECTION_PARAM_DOC`` שובץ כאן כמו שהוא, כ-3,000 תווים שנוסעים בכל ``tools/list``
# של כל סשן, גם אצל מי שלא קורא Markdown לעולם. שני הכלים עוברים באותה פונקציה בדיוק
# (``docs_handlers.answer_section``, ומתחתיה ``doc_sections.find_sections``), ושני התיאורים
# יושבים באותה רשימת כלים — ``codekeeper_docs_get_section`` ציבורי, ונרשם בכל פריסה שיש
# לה מראה, כלומר תמיד בייצור (``app.create_app``). לכן הפניה בשם הכלי והפרמטר, כששם הכלי
# נשתל מ-``docs_handlers.SECTION_TOOL_NAME`` ולא מוקלד. **מתי לחזור לשיבוץ:** כשיתברר
# שלקוח אינו טוען את הסכימה של הכלי האח, ולכן אינו רואה את הכללים שם.
#
# **מה שנשאר כאן הוא רק מה שייחודי לקובץ שמור**, והקריטי ראשון, מהנימוק שכתוב ליד
# ``_SECTION_PARAM_DOC``: לקוח שמקצר תיאור פרמטר לכ-120 תווים רואה רק את ההתחלה. ולכן
# שני התיאורים **נפתחים** ב-:data:`_FILE_ID_FOLLOW_UP` (WARN-003), ומיד אחריו "רק
# Markdown". המספרים של העימוד נשתלים מ-``docs_handlers`` ואינם נכתבים כטקסט, כמו ב-
# :func:`_build_query_doc`: בכלי הזה ברירת המחדל בסכימה היא ``null`` ("לא נשלח"), ולכן
# התיאור הוא המקום היחיד שבו הסוכן רואה אותה.

#: **קריאה בכמה שלבים חייבת לנקוב בגרסה** (#3472, WARN-003). מפה ← סעיף ← העמוד הבא ←
#: ``lines`` על ``line_range`` שחזר: לפי ``file_name`` כל שלב קורא את הגרסה **האחרונה**
#: (``_latest_fresh``, בכוונה), וגרסה ששמר סשן אחר באמצע נותנת עמוד שנפתח באמצע מילה או
#: חיבור של שתי גרסאות — בלי שום סימן חוץ מ-``file.version`` שהשתנה. ``file_id`` קורא את
#: המסמך של הגרסה שהוא נוקב בו (``get_file_by_id``), ולכן כל השלבים קוראים את אותה גרסה.
#: שומר ברמת הקוד הוא שינוי גדול ונפרד; כאן זה המשפט, **בתחילת** שני התיאורים — ההוראה
#: עצמה בתוך 120 התווים הראשונים — ובעמוד התיעוד.
_FILE_ID_FOLLOW_UP = (
    "Follow-up calls (a section, the next page, lines= on a returned line_range) "
    "should pass file_id=file.id from this reply, so all of them read this one "
    "version — by file_name every call reads the latest. "
)


def _build_file_sections_docs() -> tuple[str, str]:
    """התיאורים שהסוכן קורא על ``toc`` ועל ``section``, בסדר הזה."""
    refusals = (
        " A file that is not Markdown — by its language, or by a .md / .markdown "
        "name — is refused as not_markdown; a file too large to parse is "
        "too_large_for_sections, with its bytes and the max; and a file the "
        "parser refuses returns that refusal (too_many_lines, too_many_tokens, "
        "inconsistent_line_endings, too_many_sections). Each of these carries a "
        "hint to read the file with lines= or query= instead. A reply that "
        f"would not fit {answer_size.OUTPUT_BYTE_BUDGET} bytes as sent gives up "
        "the file's metadata: file.tags first (file.tags_truncated: true), then "
        "file.description whole (file.description_bytes says how big it was, and "
        "hint names codekeeper_update_file_description, to replace it). A "
        "refusal (ok: false) gives up its tags from the end, before its own "
        "lists; a successful reply gives up its metadata only when that alone "
        "keeps it from fitting whole, or when the metadata is bigger than all "
        "the rest of a cut reply. file_name with "
        "version reads that version; file_id reads the version it names and "
        "ignores version."
    )
    toc_doc = (
        _FILE_ID_FOLLOW_UP
        + "Markdown files only: pass toc=true to get the file's heading map "
        "INSTEAD of the content — every heading with its level, breadcrumb, "
        "line_range and approx_bytes (the size of its section), plus "
        "section_count, which counts every heading even when the map is cut. "
        "toc_truncated: true means the map was cut from the end — at "
        f"{docs_handlers._TOC_MAX} headings, or earlier so the reply fits "
        f"{answer_size.OUTPUT_BYTE_BUDGET} bytes as sent. A heading past the "
        "cut is still readable by its name when no other heading has that "
        "name; a repeated name is ambiguous_section, and lines= reads the "
        "line_range each candidate carries. And query finds the lines that "
        "hold any heading's text, for lines= to read from there. A map "
        "that does not fit even empty is answer_too_large, with bytes (what "
        "the reply needed with the map empty) and max "
        f"({answer_size.OUTPUT_BYTE_BUDGET}). max_depth limits the map to its "
        "top levels — see that parameter. Then read one "
        'section with section="<its title>". toc is a mode of its own: with '
        "section, query or lines it is refused as toc_and_section, "
        "toc_and_query or toc_and_lines." + refusals
    )
    section_doc = (
        _FILE_ID_FOLLOW_UP
        + "Markdown files only: return ONE section INSTEAD of the content — pass "
        "toc=true first for the file's heading map. How a heading is matched — "
        "full equality, identifier shortcuts such as K11, headings written with "
        "backticks, repeated names, suggestions, what is cut to fit and the "
        "length ceiling — is exactly the `section` parameter of "
        f"{docs_handlers.SECTION_TOOL_NAME}: one function answers both tools, so "
        "the rules are read there."
        + " In this tool a line_range is read with lines=, and a heading that "
        "neither a cut candidate list nor a cut map shows is found with query, "
        "which returns the lines that hold its text."
        " The reply carries the section's content with its subsections "
        "included, its breadcrumb and line_range, its direct subsections and "
        "its prev/next neighbors. A long section is paged: max_chars "
        f"(default {docs_handlers.MAX_CHARS_DEFAULT}, "
        f"{docs_handlers.MAX_CHARS_MIN}-{docs_handlers.MAX_CHARS_MAX}) caps "
        "each reply, and while truncated is true, call again with "
        "offset=next_offset. A page is also cut to fit "
        f"{answer_size.OUTPUT_BYTE_BUDGET} bytes as sent, so a page of "
        "Hebrew, CJK or emoji text can end before max_chars — then "
        'truncation_reason is "byte_budget", and next_offset is where it '
        "really ended. subsections lists at most "
        f"{docs_handlers._TOC_MAX}, with subsections_truncated: true when "
        "more were cut; a section whose headings alone do not fit is "
        "section_too_large, with bytes (what the smallest page with any content "
        "needed), "
        f"max ({answer_size.OUTPUT_BYTE_BUDGET}) and its line_range — read those "
        "lines instead. section with query or lines is refused as "
        "section_and_query or section_and_lines; max_chars or offset without "
        "section as max_chars_without_section or offset_without_section; and "
        "an empty section as empty_section — the heading map is toc=true."
        + refusals
    )
    return toc_doc, section_doc


_FILE_TOC_DOC, _FILE_SECTION_DOC = _build_file_sections_docs()


# תיאור הפרמטר ``max_depth`` — ב-``codekeeper_docs_get_section`` וב-``codekeeper_get_file``.
#
# **נפתח במתי להשתמש**, ולא במה הפרמטר עושה: לקוח שמקצר תיאור פרמטר לכ-120 תווים (ההערה
# ליד ``_SECTION_PARAM_DOC``) רואה רק את ההתחלה, ומה שסוכן צריך לדעת שם הוא שיש דרך לקבל
# מפה של פרקים בלבד. אחר כך שלושה דברים שאינם נראים מהמפה עצמה: שהעומק נספר לאורך
# ה-breadcrumb ולא לפי ``level``; ש**ההגבלה לבדה משאירה את ``toc_truncated`` כבוי** — הוא
# נדלק רק כשהמפה המוגבלת עצמה נחתכת — והסימן להגבלה הוא ``hidden_subsections`` על
# הכותרות שבגבול העומק, כולל מתי הוא **אינו** מופיע, כדי שסוכן לא יסיק מהיעדרו שמשהו
# השתבש; ושההגבלה היא של המפה בלבד. **בכותרות שבגבול, ולא "לא על השורש"**: ב-
# ``max_depth=1`` השורש הוא הגבול ונושא את השדה. ובלי ``…`` — בתיאור פרמטר הן נקראות
# כטקסט שנחתך. **גוף אחד ושני הקשרים**: מה שמשתנה בין הכלים הוא איפה יש מפה, והסירוב
# שיש רק בכלי הקבצים. המספרים נשתלים מהקבועים ולא מוקלדים.
def _build_max_depth_doc(where: str, refusal: str = "") -> str:
    return (
        "For a file whose chapters repeat the same subheadings: pass max_depth=2 "
        "to get the root heading and its chapters only, pick a chapter, then read "
        f"it as a section. Limits the heading map {where} to headings at most "
        "max_depth deep, counted along the breadcrumb — the root heading is depth "
        "1 — and not by level, so a heading under a skipped level (# then ###) "
        "still shows. The map is limited on purpose, and that alone leaves "
        "toc_truncated off: it turns on only when the limited map is itself cut, "
        f"at {docs_handlers._TOC_MAX} headings or to fit "
        f"{answer_size.OUTPUT_BYTE_BUDGET} bytes. A heading at the depth limit "
        "carries hidden_subsections with the number of headings hidden under it; "
        "a heading at the limit with nothing hidden under it does not carry the "
        "field. In the map reply (mode: toc), section_count still counts every "
        "heading. Every reply that carries a map echoes max_depth as "
        f"enforced — clamped to {docs_handlers.MAX_DEPTH_MIN}-"
        f"{docs_handlers.MAX_DEPTH_MAX}, not refused — and a value deeper than "
        "the file hides nothing. Only the map is limited: a heading asked for by "
        "name is found at any depth, and suggestions and ambiguous_section "
        "candidates are never limited."
        + refusal
    )


_DOCS_MAX_DEPTH_DOC = _build_max_depth_doc(
    "(the reply with no section, and the map a section_not_found carries)")
_FILE_MAX_DEPTH_DOC = _build_max_depth_doc(
    "(toc=true, and the map a section_not_found carries)",
    " Without toc or section it is refused as max_depth_without_toc.")


# תיאור הפרמטר ``whole_document`` של ``codekeeper_docs_get_section``.
#
# **נפתח במתי להשתמש** — כשהגעת עם נתיב ולא עם כותרת — ולא במה הפרמטר עושה, מאותו
# נימוק שמעל ``_build_max_depth_doc``: לקוח שמקצר תיאור פרמטר לכ-120 תווים רואה רק את
# ההתחלה. אחר כך מה שסוכן צריך כדי לסמוך על מה שקיבל: מה סעיף לעולם אינו מגיע אליו;
# שאין פרסור, ולכן גם קובץ שהמפה מסרבת לו נקרא; שהטקסט הוא של ``codekeeper_get_repo_file``
# ושהשער לא השתנה; ``encoding`` ומה ``latin-1`` אומר בו; העימוד; והסירובים. המספרים
# והקודים נשתלים מהקבועים ולא מוקלדים.
_WHOLE_DOCUMENT_DOC = (
    "When you came with a path and not a heading — a file named in a trigger "
    "table, say — pass whole_document=true for the whole file from line 1: front "
    "matter and anything before the first heading included, which no section "
    "reaches. The file is not parsed, so a file whose heading map is refused "
    "(too_many_lines, too_many_tokens, inconsistent_line_endings, "
    "too_many_sections) is still read whole. Which files can be read does not "
    "change — the `path` parameter's rules and the secrets policy — and content "
    "is the text codekeeper_get_repo_file returns for the same file and ref; a "
    f"file over {MAX_FILE_SIZE_FOR_DISPLAY // 1024}KB is unreadable_too_large. The "
    "reply is mode: document, with encoding, the mirror's decoding label: latin-1 "
    "is a fallback that decodes any bytes, so read it as a warning, not as a "
    "detection. It is paged like a section: max_chars "
    f"(default {docs_handlers.MAX_CHARS_DEFAULT}, "
    f"{docs_handlers.MAX_CHARS_MIN}-{docs_handlers.MAX_CHARS_MAX}) and offset — "
    "while truncated is true, call again with offset=next_offset — and a page is "
    f"also cut to fit {answer_size.OUTPUT_BYTE_BUDGET} bytes as sent, with "
    'truncation_reason "byte_budget" and next_offset where it really ended. With '
    f"section it is refused as {docs_handlers.SECTION_AND_WHOLE_DOCUMENT}, with "
    f"max_depth as {docs_handlers.MAX_DEPTH_AND_WHOLE_DOCUMENT}; "
    "include_subsections means nothing here."
)


# תיאור הכלי ``codekeeper_read_batch`` ותיאור הפרמטר ``items`` שלו.
#
# **בתיאור הכלי רק מה שסוכן חייב לדעת לפני שהוא קורא לו** — מה הוא מקבל,
# שכישלון פריט אינו מפיל את הקריאה, שכל פריט נספר מול מכסת הקצב, והתקרה.
# כל השאר ב-``items``, מאותו נימוק שמעל ``_OUTLINE_PARAM_DOC``: תיאור כלי
# נחתך אצל הלקוח, ו-``tests/test_mcp_server_build.py`` אוכף את התקרה שלו.
#
# **והמספרים נשתלים מהקבועים ולא מוקלדים** — פרוזה שרצה בזמן ריצה נבנית
# מהקבוע עצמו (``prose-restates-code-fact``), כמו ``MAX_PATH_CHARS`` בתיאור
# הנתיב של ``codekeeper_docs_get_section``.
def _build_read_batch_description() -> str:
    return (
        "[Admin] Read many documentation sections and repo files in ONE call "
        "instead of one call each — e.g. every pattern a review round must read. "
        "`items` is a list; each item is {kind: \"section\", path, section?, repo?} "
        "(the arguments of codekeeper_docs_get_section) or {kind: \"file\", repo, "
        "path, lines?} (those of codekeeper_get_repo_file). Answers come back in "
        "request order as {index, request, result}, and each `result` is exactly "
        "what that single tool returns for the same arguments, errors included — "
        "a missing file or section fails only its own item. Each repo is read at "
        "ONE commit for the whole call. Every item counts as one call against the "
        "per-minute rate limit, and a batch holds at most "
        f"{read_batch.MAX_BATCH_ITEMS} items. Items are read one after another, "
        "never in parallel, and never cut: an item bigger than a whole answer may "
        "be gets item_too_large, and items that did not fit or were not reached "
        "in time are listed in `unread` with `unread_reason` — send those again. "
        "The `items` parameter has the details."
    )


def _build_read_batch_items_doc() -> str:
    return (
        "The items to read, in the order the answers should come back. A SECTION "
        "item {\"kind\": \"section\", \"path\", \"section\", \"repo\"} reads like "
        "codekeeper_docs_get_section with only those arguments: path and repo "
        "mean what they mean there (repo defaults to the first MCP_DOCS_REPO "
        "entry), no section returns the page's table of contents, and paging "
        f"stays at that tool's defaults (max_chars {docs_handlers.MAX_CHARS_DEFAULT}, "
        "offset 0) — page a longer section with codekeeper_docs_get_section "
        "itself. A FILE item {\"kind\": \"file\", \"repo\", \"path\", \"lines\"} "
        "reads like codekeeper_get_repo_file with those arguments; without lines "
        "it is the whole file. Items take no ref: every repo is read at its "
        "default branch, pinned to one commit for the whole call, and an item "
        "whose answer came from a commit carries it as resolved_commit. Any other "
        "key, or a value of the wrong type, answers invalid_item with the "
        "problems, for that item only. The whole answer is at most "
        f"{answer_size.OUTPUT_BYTE_BUDGET} bytes as sent: items fill it in "
        "request order, the first one that does not fit stops the answer, and it "
        "and every item after it are listed in unread with unread_reason "
        "byte_budget. An item larger than that on its own answers item_too_large "
        "with its bytes, the max, and read_with — the single tool to read it "
        "with (a file item can narrow itself with lines). Nothing is read later "
        f"than {read_batch.DEADLINE_SECONDS:g} seconds after the server received "
        "the call: the items not reached by then are listed in unread with "
        "unread_reason timeout. Duplicate items are allowed, and items that read "
        "the same file share one read and one parse. A batch of N items costs N "
        "calls of the per-minute rate limit, decided before anything is read; "
        f"more than {read_batch.MAX_BATCH_ITEMS} items (fewer where that limit is "
        "lower) is refused as too_many_items, and an empty list as missing_items."
    )


_READ_BATCH_DESCRIPTION = _build_read_batch_description()
_READ_BATCH_ITEMS_DOC = _build_read_batch_items_doc()

# Shared annotations: every tool here is a non-destructive, idempotent read over
# the user's own bounded data store (service-prefixed to avoid cross-connector
# collisions on generic names like get_file / list_files).
_READ_ONLY_TOOL = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

# File-write tools (save/edit/append/create-note). These saves are append-only
# or additive (a file update creates a new version and never overwrites), so
# they are non-destructive; not idempotent because repeating one adds another
# version/note each time.
_WRITE_TOOL = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,
    "openWorldHint": False,
}

# In-place update: overwrites a stored value rather than appending a version.
# Idempotent (same input twice ⇒ same final state). Two tools carry it —
# ``codekeeper_update_file_description`` and ``codekeeper_cancel_note_reminder``
# — and ``destructiveHint`` is ``True`` for each for a *different* reason
# (``codekeeper_update_note`` carried it too, until the stamp: see
# ``_REPLACE_IN_PLACE_TOOL``):
#
# - **תיאור קובץ:** אין היסטוריה **בכלל**. העדכון הוא ``$set`` על מסמך
#   הגרסה האחרונה ואינו יוצר גרסה, ולכן התיאור הקודם נעלם ברגע הכתיבה
#   ואינו ניתן לשחזור משום מקום. כאן ``True`` אינו המקרה הגרוע אלא המקרה
#   היחיד.
# - **ביטול תזכורת:** מוחק את מסמכי התזכורת של הפתק, בלי היסטוריה. ביטול
#   שני משאיר את אותו מצב — אין תזכורת — ולכן אידמפוטנטי, גם כשהתשובה
#   שונה (``cancelled: null`` בפעם השנייה).
#
# כלומר הערכים משותפים והנימוק אינו — ולכן הוא כתוב לכל אחד ולא לאחד.
_UPDATE_IN_PLACE_TOOL = {
    "readOnlyHint": False,
    "destructiveHint": True,
    "idempotentHint": True,
    "openWorldHint": False,
}

# מצא-והחלף בפתק: דורס כמו ``_UPDATE_IN_PLACE_TOOL``, אבל **אינו
# אידמפוטנטי** — וזה נמדד, לא הונח. ``_apply_edit`` על גוף ``"a"`` עם
# ``old="a"``/``new="aa"`` ו-``replace_all`` נותן ``"aa"`` ← ``"aaaa"`` ←
# ``"aaaaaaaa"``: כל קריאה חוזרת משנה את המצב שוב. גם בלי ``replace_all``
# הקריאה השנייה אינה no-op אלא ``no_match``.
#
# ההבדל אינו סמנטי בלבד: ``idempotentHint`` שגוי מזמין לקוח לנסות שוב
# אחרי timeout, וניסיון חוזר כאן מכפיל את ההחלפה על גוף שכבר הוחלף.
#
# **וגם ``codekeeper_set_note_reminder``**, מאותה סיבה בשני הצירים: קביעה
# מחליפה את התזכורת הקיימת של הפתק, בלי היסטוריה (``destructiveHint``),
# וקביעה חוזרת עם ``in_minutes`` נמדדת מעכשיו של **אותה** קריאה, כך שניסיון
# חוזר אחרי timeout דוחה את התזכורת (``idempotentHint: False``).
#
# **וגם ``codekeeper_update_note``**, מאז החותמת "הוחלט בלעדיך". דורס במקום
# (``destructiveHint``), וזה נשאר ``True`` גם אחרי שנוספה היסטוריה: השחזור חסום
# ל-``NOTE_VERSION_RETENTION`` גרסאות אחרונות, ולכן אחרי מספיק עריכות המקור נדחף
# החוצה — ההנחיה ללקוח מתארת את המקרה הגרוע, לא את הרגיל. **ואינו אידמפוטנטי:**
# ``decided_without_you=true`` בקריאה חוזרת הוא הדלקה חדשה — זמן ואסימון חדשים,
# ו"נראתה" נמחק (``sticky_notes_target.decision_stamp_lit``) — כלומר ניסיון חוזר
# אחרי timeout מחזיר את החותמת מעל הטקסט אצל משתמש שכבר ראה אותה. בלי החותמת
# הכלי כן אידמפוטנטי, אבל האנוטציה היא של הכלי ולא של קריאה אחת. ההגדרה של
# ``idempotentHint`` — ``ToolAnnotations`` ב-``mcp/types.py`` (``mcp`` 1.28.1):
# "calling the tool repeatedly with the same arguments will have no additional
# effect on the its environment".
_REPLACE_IN_PLACE_TOOL = {
    "readOnlyHint": False,
    "destructiveHint": True,
    "idempotentHint": False,
    "openWorldHint": False,
}

# Admin-only repo-browser tools (Phase D). Registered ONLY when a repo_backend
# is supplied — they read the mirror.
_REPO_BROWSER_TOOLS = frozenset(
    {
        "codekeeper_list_repos",
        "codekeeper_list_repo_tree",
        "codekeeper_get_repo_file",
        "codekeeper_search_repo",
        # אדמין **בהחלטה ולא בירושה**: פריטי הסעיף שלו משקפים כלי ציבורי,
        # אבל הצורך נולד מסוכן הריוויו של האדמין, פריטי הקובץ ממילא דורשים
        # אדמין, ומשטח ציבורי שמכפיל עלות פרסור בקריאה אחת אינו נחוץ היום.
        read_batch.TOOL_NAME,
    }
)

# Admin-only repo *note* tools. Also admin-gated, but registered ALWAYS: a note
# lives in ``sticky_notes`` and needs only the notes backend. That difference is
# exactly why the set is split — a single set could not express both "hidden
# from non-admins" and "registered unconditionally".
_REPO_NOTE_TOOLS = frozenset(
    {
        "codekeeper_list_repo_notes",
        "codekeeper_list_repo_note_paths",
        "codekeeper_create_repo_note",
    }
)

# What AdminAwareFastMCP hides from tools/list for non-admins — but hiding is UX
# only, NOT access control: every one of these also calls require_admin(ctx) in
# its body.
_ADMIN_TOOLS = _REPO_BROWSER_TOOLS | _REPO_NOTE_TOOLS


logger = logging.getLogger(__name__)


#: The pool the write tools run on. One worker, so exactly one write body is in
#: flight at a time — the ordering the tools had while every body sat on the
#: event loop, and which #3379 would otherwise have taken away. Claude Code does
#: send tool calls in parallel, so that is a live case and not a thought
#: experiment.
#:
#: **Why a pool and not a lock.** The first version of this took a
#: ``threading.Lock`` inside the worker thread. That kept writes mutually
#: exclusive but cost two things, both measured afterwards. A writer waiting on
#: the lock still occupied a slot in the loop's single default executor, so once
#: enough writes were in flight the *reads* queued behind them — the class of
#: failure this whole change exists to remove, moved from the loop to the pool.
#: And a lock grants in no defined order, so above that executor's size the
#: writes themselves finished out of the order they were sent in, which is the
#: one property the lock was there to restore.
#:
#: A pool of one worker gives both back without a lock at all. A waiting write
#: sits in this pool's queue instead of holding a thread the readers need, and
#: ``ThreadPoolExecutor`` feeds its worker from a ``queue.SimpleQueue``
#: (CPython ``concurrent/futures/thread.py``), so the worker takes them in
#: submit order.
#:
#: **The price, said plainly.** One queue means writes by *different* users wait
#: for each other, and a write body is seconds long. Reads never wait for a
#: write — they keep going to ``asyncio.to_thread`` and the shared executor.
#: Narrowing this to a queue per user is a real option; it is not this change,
#: and :data:`_SLOW_WRITE_QUEUE_WAIT` is what will say whether it is needed.
#:
#: **It is not a substitute for atomic writes, and must not be read as one.**
#: The check-then-act gaps in the write path (version allocation in
#: ``save_code_snippet``, ``update_note`` without ``expected_content``) are
#: races against the **bot and the webapp**, which run in other processes
#: entirely and never touch this queue. A queue inside one process cannot close
#: a cross-process race. It closes exactly the window this change would
#: otherwise have opened inside the MCP process, no more. The real fix — a
#: unique index with retry, plus conditional update returning ``conflict`` — is
#: tracked separately.
#:
#: **What cancellation does to a queued write — measured, both ways.** A write
#: that is cancelled while still waiting its turn **never runs**: asyncio
#: cancels the underlying ``concurrent.futures.Future`` through
#: ``_chain_future``, and ``_WorkItem.run`` checks
#: ``set_running_or_notify_cancel()`` before it calls anything. A write that is
#: cancelled **after** its body started runs to completion regardless — a
#: synchronous body cannot be interrupted, on a thread or on the loop — and the
#: caller simply stops waiting for it. Both were measured against this code, not
#: read off the documentation. The practical consequence is worth stating: a
#: client that times out and retries can have the first write still land, so the
#: retry is a second write and not a replacement for the first.
#:
#: **At shutdown the in-flight write finishes.** ``ThreadPoolExecutor`` worker
#: threads are not daemons and the interpreter joins them on the way out, so a
#: deploy that stops the process waits for the write that is running rather than
#: cutting it in half. A deep queue therefore delays shutdown; that is the right
#: trade for a write path, and it is a property worth knowing before someone
#: widens the queue.
#:
#: **Built at import, not lazily.** A lazily built shared resource has to
#: publish a guard and a value, and whoever arrives between the two gets the
#: empty one; building it here removes that shape instead of guarding against
#: it.
#:
#: **Do not import this module into a gevent process.** After
#: ``monkey.patch_all`` a ``ThreadPoolExecutor`` produces greenlets rather than
#: OS threads (``docs/observability/asyncio-loop-safety.rst``), and this queue
#: would stop being a thread boundary at all. The MCP service runs under
#: uvicorn, and the gevent webapp reaches ``mcp_server`` only through
#: ``oauth_identity`` and ``token_store`` — neither of which imports this
#: module. That was checked, and it is an assumption a future import can break.
_WRITE_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mcp-write")

#: How long a write may wait for the queue before the wait is worth a WARNING.
#:
#: Picked against this service's own numbers rather than a round figure. A
#: ``save_file`` body ran 7.5s at p95 when this was set (before the service
#: moved to Frankfurt, next to Mongo, on 2026-09-16), so a threshold below one
#: whole body would fire every time two writes from the same agent arrive
#: together — the ordinary case, and an alert that fires on the ordinary case
#: is noise. Past this, the caller waited for more than one complete write
#: ahead of it, which is the shape of a queue that is not draining rather than
#: of a busy moment. **The 7.5s figure is stale:** the Frankfurt service's logs
#: (2026-09-16 to 2026-09-21) show ``ran`` between 0.012s and 1.993s over 30
#: writes, so today the threshold sits well above five whole bodies — still a
#: queue that is not draining, and not worth lowering until a slow write shows
#: up in those logs.
_SLOW_WRITE_QUEUE_WAIT = 10.0

#: ``FastMCP.add_tool``'s own signature, read once at import so that the
#: position of ``annotations`` is never a number written down here.
_ADD_TOOL_SIGNATURE = inspect.signature(FastMCP.add_tool)


def _cpu_budget() -> str:
    """What the container is actually allowed, as opposed to what Python sees.

    ``os.cpu_count()`` is the machine's CPU count, and CPython says so in as
    many words: *"This number is not equivalent to the number of CPUs the
    current process can use."* Inside a container it is the host's, while the
    service may be allowed a fraction of one core — and until #3391 the read
    pool was sized from the former. Printing the quota beside it is what turned
    that gap from a suspicion into a number, and it stays on the capacity line
    because the quota is still what the pool's threads share.

    cgroup v2 keeps it in ``cpu.max`` as ``"<quota|max> <period>"``; v1 splits
    it across two files, with ``-1`` meaning unlimited. Neither is guaranteed to
    exist, and reading them is best effort: this runs during startup, and a
    missing or unreadable file must not be the reason a deploy fails.
    """
    try:
        raw = pathlib.Path("/sys/fs/cgroup/cpu.max").read_text().split()
        quota, period = raw[0], raw[1]
        if quota == "max":
            return "cgroup v2: unlimited"
        return f"cgroup v2: {int(quota) / int(period):.2f} cpu"
    except (OSError, ValueError, IndexError):
        pass
    try:
        quota = int(pathlib.Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read_text())
        period = int(pathlib.Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read_text())
        if quota < 0:
            return "cgroup v1: unlimited"
        return f"cgroup v1: {quota / period:.2f} cpu"
    except (OSError, ValueError, ZeroDivisionError):
        return "unavailable"


def _mib(n: int) -> str:
    """Bytes as mebibytes with one decimal — the unit Render's plan names use.

    Not ``webapp/size_format.py`` on purpose: that formatter prints decimal
    ``KB``/``MB`` for UI text and wraps the value in bidi isolation marks, which
    a log line must not carry; this one prints binary ``MiB``, the unit the
    plan and the cgroup limit are stated in.
    """
    return f"{n / (1024 * 1024):.1f}MiB"


#: The value at or above which a cgroup v1 memory limit means "no limit".
#:
#: v2 says it in a word — ``memory.max`` reads ``max`` — but v1 has no word
#: for it: ``memory.limit_in_bytes`` is reset to unlimited by writing ``-1``
#: (``Documentation/admin-guide/cgroup-v1/memory.rst``) and then reads back as
#: the counter's ceiling, ``PAGE_COUNTER_MAX * PAGE_SIZE`` with
#: ``PAGE_COUNTER_MAX = LONG_MAX / PAGE_SIZE`` on 64-bit
#: (``include/linux/page_counter.h``) — ``LONG_MAX`` rounded down to a page,
#: 9223372036854771712 on the CI image this repository runs on. Anything at or
#: above 2**62 (four exbibytes) is that sentinel, not a limit a machine has.
_CGROUP_V1_UNLIMITED_FLOOR = 2**62


def _memory_limit() -> tuple[int | None, str]:
    """The memory this container may use, in bytes — or ``None`` when no finite limit is readable.

    Read the way :func:`_cpu_budget` reads the CPU quota, and for the same
    reason: this is the number the read pool is sized from, and it has to come
    from the container in front of us rather than from a constant in the
    repository. The service already moved plans and regions once (#3391), and
    a hard-coded 512MB would have described the old one.

    cgroup v2 keeps it in ``/sys/fs/cgroup/memory.max`` as a single value — an
    integer, or the word ``max`` for no limit (``admin-guide/cgroup-v2``).
    cgroup v1 keeps it in ``memory/memory.limit_in_bytes``, where "no limit"
    reads as a number next to ``LONG_MAX`` — see
    :data:`_CGROUP_V1_UNLIMITED_FLOOR`. The second value returned is what the
    capacity line prints: the limit with its cgroup version, ``unlimited``, or
    ``unavailable`` when neither file could be read.

    The file contents are external input. Every parse sits under the same
    narrow ``except`` the CPU reader uses, and a shape that does not parse is
    "unavailable" — never an exception on the startup path. ``None`` is the one
    answer for "no file", "cannot parse" and "no limit", deliberately: in all
    three the formula has no budget to work from and the caller takes the
    conservative fallback either way. The display string is what keeps the
    three apart in the log.
    """
    try:
        raw = pathlib.Path("/sys/fs/cgroup/memory.max").read_text().split()
        value = raw[0]
        if value == "max":
            return None, "cgroup v2: unlimited"
        limit = int(value)
        return limit, f"cgroup v2: {_mib(limit)}"
    except (OSError, ValueError, IndexError):
        pass
    try:
        limit = int(pathlib.Path("/sys/fs/cgroup/memory/memory.limit_in_bytes").read_text())
        if limit >= _CGROUP_V1_UNLIMITED_FLOOR:
            return None, "cgroup v1: unlimited"
        return limit, f"cgroup v1: {_mib(limit)}"
    except (OSError, ValueError):
        return None, "unavailable"


# ---------------------------------------------------------------------------
# The read pool is sized from the container's **memory** quota. The constants
# below are the measurements it is sized from, and each names where its number
# came from and when — a number without that is a number nobody can re-check.
#
# Why memory and not CPU: for a Mongo or disk read, twelve threads on half a
# core are fine, they sleep. For pure-Python parsing there is no CPU
# parallelism at all under the GIL, so what a wider pool buys is only *memory*
# parallelism — N parse trees alive at once, with nothing to show for it in
# throughput. The memory budget is the binding constraint; the CPU quota is
# printed beside the result on the capacity line, not used in it.
# ---------------------------------------------------------------------------

#: The smallest pool this service runs with, and the size it falls back to when
#: no memory limit is readable.
#:
#: Two, not one: the floor exists so that one Mongo read stuck on the network
#: cannot stall every other read, and two is the smallest size with that
#: property. Every unit above it is memory the formula said the container does
#: not have. The same value is the fallback because, with the limit unknown,
#: the cost of being too narrow is visible — slow reads, and the capacity line
#: says why — while the cost of being too wide is an OOM kill nobody can
#: attribute. That is the fail-closed choice :func:`_declares_write` makes, for
#: the same reason; and it is explicitly not ``os.cpu_count() + 4``, the number
#: this sizing exists to stop relying on.
_READ_POOL_FLOOR = 2

#: The largest pool this service runs with, whatever the plan: the width
#: production already ran before #3391 (``read pool 12 threads`` on the
#: capacity line), so a move to a larger plan cannot widen the pool past a
#: width the service has survived without somebody deciding it. Two reasons
#: it is a hard bound and not just a formula: above it, more threads are only
#: more concurrent parses of a GIL-bound parser; and the per-thread cost the
#: formula divides by is the parse, which understates what an admin range read
#: holds (see :data:`_PARSE_COST_BYTES`), so the formula must not be allowed
#: to scale that understatement up with the plan. The first version used
#: CPython's own default-executor ceiling of 32; the review of #3429 brought it
#: down to the measured production width.
_READ_POOL_CAP = 12

#: RSS of the idle service in production: 91.5MB, flat for seven hours on the
#: Frankfurt service (Render metrics ``memory_usage``, 2026-09-19). Higher than
#: the 54.5MB a bare ``build_app`` measures locally, because production carries
#: the Mongo connection pool, the PostHog client and the mirror autosync
#: thread — which is why the production number is the one used.
_PROCESS_BASELINE_BYTES = 92 * 1024 * 1024

#: Everything the process holds beyond the baseline that is *not* the parse
#: being budgeted for: Mongo results, grep output up to the byte budget, the
#: autosync fetch, the one write in flight. Sized from what was observed, not
#: guessed: over a full day of agent traffic the working set peaked at
#: 152–157MB against the 92MB baseline (Render metrics, 2026-09-20), so the
#: margin is that gap.
_NON_PARSE_MARGIN_BYTES = 64 * 1024 * 1024

#: RSS growth per byte of input while a parse is alive — the **peak** during
#: the parse, because that is what N parses in flight hold at once; what
#: ``parse_document`` retains afterwards is smaller.
#:
#: **How the peak is measured** (``scripts/measure_md_parse_cost.py``, whose
#: docstring has the whole method). ``VmHWM`` is the peak of the process's
#: whole life, so the measuring child **resets** it to the current RSS right
#: before the parse — it writes ``5`` to ``/proc/self/clear_refs`` — and counts
#: the peak from the RSS just before the parse. Without the reset (the method
#: from #3429 until #3467) the baseline was the higher of the RSS and that
#: earlier peak, and memory the process had reached and released before the
#: parse — mostly the buffer of the file read — hid whatever the parse
#: allocated below it: about half a MB on a 512KB input, always in the "fits"
#: direction. The reset is proven on every run and stops the script loudly
#: when it cannot be made (Linux only, ``5`` since 4.0); every number in this
#: comment was re-measured with it. Two more corrections ride with it, both
#: against the same bias: each memory measurement runs on 40 memory layouts
#: (``LAYOUT_SEEDS`` — the same parse of the same input differs by up to
#: ~0.9MB between layouts, and which layouts land high depends on the exact
#: program, so one run is a draw), and what is judged is an upper
#: bound — the maximum plus the lag of the kernel's per-CPU RSS counters
#: (``counter_lag_bound_bytes``), with the measuring child pinned to one CPU
#: so that lag is one CPU's. The pin is the measurement's, not the server's.
#:
#: **Which parser this number describes.** ``services.md_parser`` (the pinned
#: ``markdown-it-py``), one parse per fresh process — the more expensive of
#: the two parsers ``codekeeper_docs_get_section`` runs (``_PARSERS`` in
#: ``mcp_server/docs_handlers.py``: ``services.rst_parser`` for ``.rst``,
#: ``services.md_parser`` for ``.md``), and the only one
#: ``codekeeper_get_file`` runs with ``toc`` or ``section`` (saved files are
#: read by section only when they are Markdown). The RST parser is far cheaper by the
#: same method (2026-09-27, with the reset, over the 40 layouts): the
#: repository's RST corpus tiled to the read ceiling peaks at 2.0 bytes per
#: input byte — the method before the reset showed nothing at all, the
#: pre-parse peak hiding it — its densest page (``docs/modules/index.rst``)
#: tiled to the ceiling at 7.0, and a hostile shape of one-character headings
#: at 90.8 **without a ceiling** — 44.3MiB for one parse, above the 35.2MiB
#: the formula grants a thread. That is why the RST path has had a section
#: ceiling since the review of #3429 (today ``doc_sections.MAX_SECTIONS``,
#: 50,000, the default of both parsers, which the tool does not override):
#: the same shape then stops at 20.2MiB (41.4 bytes per input byte), inside
#: the allowance, and no real page comes near the ceiling.
#: ``scripts/measure_md_parse_cost.py`` measures both parsers; run it when
#: either of them changes.
#:
#: The cost scales with the document's **density**, not its size. Tiled to
#: the read ceiling, the repository's Markdown corpus (a median of ~27 block
#: tokens per KB) peaks at 24.6 bytes per input byte, and its densest real
#: document (``CLOUD.md``, ~170 tokens per KB) at 72.4 — 73.2 as an upper
#: bound — on markdown-it-py 4.2.0; on 3.0.0 the same script gives 24.7 and
#: 72.8 (upper bound 73.6), so the upgrade does not move the cost (2026-09-27,
#: with the reset, over the 40 layouts). **That shape costs more than the
#: constant, and always did.** 72 was set in #3429 from one reading of it,
#: 71.7, rounded up, with the gap called margin; over 40 layouts the same
#: shape on that day's parser (3.0.0) peaks anywhere from 71.2 to 72.8, so
#: 71.7 was one draw, and the method used since — the pre-parse peak hiding
#: about half a MB — read it lower still (70.1 and 71.2), which kept the
#: shortfall from showing. **The constant holds only because of the parser
#: ceilings of #3391 (#3467):** the tool refuses both tiled shapes at
#: ``MAX_LINES`` before parsing (512,000 bytes of ordinary Markdown is more
#: lines than that), so the script cuts every input to what the tool still
#: parses, and what decides the constant is the adversarial input below. The
#: 110 recorded in #3391 is still not directly comparable: that figure came
#: from a denser corpus (~250 tokens per KB), which was not re-measured. A
#: parser upgrade re-runs the script, and so does a change to either ceiling;
#: none of them assumes the constant survives, and an edit by hand does not
#: move it.
#:
#: **Since #3391 the constant also bounds the adversarial case — within the
#: parser's own ceilings.** Until then it did not: a 500KB file of one-line
#: bullets had no headings for ``MAX_SECTIONS`` to count, nothing inside the
#: Markdown parser stopped it, and one parse of it cost several times this
#: allowance. ``services.md_parser`` now refuses a file over ``MAX_LINES``
#: before parsing and stops a parse at ``MAX_TOKENS``, and the worst input
#: found under both (described next to ``MAX_TOKENS`` in
#: ``services/md_parser.py``) is what holds the constant today.
#:
#: **The number that holds 72: 69.02 bytes per byte of the read ceiling —
#: 95.9% of the constant, a margin of 4.1%** (2026-09-27, markdown-it-py
#: 4.2.0, ``scripts/measure_md_parse_cost.py`` with the reset). It is an
#: upper bound, built as the method above says: the highest peak of that
#: input seen in any run with the reset, 34,959,360 bytes, plus the kernel's
#: counter lag, 380,928 bytes on the four-CPU host it ran on — 35,340,288
#: bytes over the 512,000 of the ceiling. The script's own full run gave
#: 68.61 on its 40 layouts; the documented number takes the highest run seen.
#: The peak itself spreads from 34,004,992 to 34,959,360 bytes, 92.2% to 94.8%
#: of :data:`_PARSE_COST_BYTES` (how the runs fall is next to
#: ``LAYOUT_SEEDS``), so one run that reads lower has met a layout, not a
#: change. The margin is thin, and a future run that crosses 72 is **not
#: noise**: the bound already carries the layout spread and the counter lag,
#: so crossing it means the parse got more expensive — derive the constant
#: again or tighten a ceiling; do not re-run until it passes.
#:
#: So the budget no longer rests on *what* the tool reads (the mirrored,
#: allow-listed repositories — an assumption #3466 shows is weaker than it
#: looked) but on what the parser can be made to do with any file it accepts,
#: and ``scripts/measure_md_parse_cost.py`` re-checks the bound whenever the
#: parser or its ceilings change. The RST path keeps its own instrument, the
#: section ceiling above. **This is also what makes the saved-file path safe
#: to add:** ``codekeeper_get_file`` with ``toc`` or ``section`` parses files
#: that any user wrote, so for it the content is adversarial by definition —
#: and it meets the same bound through the same ceilings, the byte ceiling of
#: :data:`_PARSE_COST_BYTES` included. Re-measured after the parser's lines
#: became the source lines (so a section's text is byte-identical to a
#: ``lines=`` read, CRLF and BOM included): 67.74 bytes per byte of the
#: ceiling, an upper bound of 34,680,832 bytes, 94.1% of the constant, the
#: worst CPU run 0.645 seconds (2026-09-28, the script's full run on its 40
#: layouts) — inside both, and below the highest run documented above.
_PARSE_RSS_PER_INPUT_BYTE = 72

#: What one parse can cost at most — the divisor of the memory budget. The
#: largest input a parse can receive is
#: :data:`~services.git_mirror_service.MAX_FILE_SIZE_FOR_DISPLAY`, and it has
#: two consumers that each hold that line on their own.
#: ``codekeeper_docs_get_section`` reads through ``RepoBackend.get_file``
#: without ``lines`` and therefore without ``max_size``, and refuses
#: ``too_large`` before it parses anything. ``codekeeper_get_file`` with
#: ``toc`` or ``section`` parses a saved file, which no mirror bounds, so it
#: measures the file itself — its UTF-8 bytes, the unit this cost is priced
#: in — against the same imported ceiling and refuses
#: ``too_large_for_sections`` before parsing (``_apply_sections_to_file`` in
#: ``mcp_server/backend.py``). Computed from the imported ceiling rather than
#: copied, so a change to the read ceiling moves the budget, and both refusals,
#: with it; ``tests/test_mcp_file_sections.py`` holds the saved-file side to
#: the same number.
#:
#: **A decision, recorded (review of #3429): the divisor is priced by the
#: parse, and the parse is not the largest thing a read thread holds.** The
#: admin-only ``codekeeper_get_repo_file`` with ``outline=true`` or ``lines=``
#: reads up to ``RANGE_READ_MAX_BYTES`` (10MiB), and the mirror holds the
#: whole blob in memory. Re-measured on 2026-09-27 with the reset, over 40
#: layouts, upper bounds in parentheses — by a harness that is **not** in the
#: repository, since the script measures the parse alone: an outline of a
#: 10MB RST file holds 80.8MiB (81.2) over the whole path with realistic
#: tiling and 91.6MiB (92.0) with hostile headings, both ending in
#: ``TooManySections``. The parse alone is 61.2MiB (the script's
#: ``outline_densest_real`` line), the rest being the 10MB of text and the
#: read that brought it in; the method before the reset put the parse alone
#: at 51MiB, the 10MB read buffer hiding the difference. A ``lines=`` read of
#: the real ``webapp/static/js/md_preview.bundle.js``, 7MB when this was
#: measured (split and minified on 2027-01-01, and far smaller since), holds
#: 29.6MiB (29.9). So the largest hold is up to 2.6 times the 35.2MiB this divisor
#: grants a thread. It stays priced by the parse because: the parse is what
#: the public tool can cost at any moment, while the range tools sit behind
#: ``require_admin``; the largest hold on a file that existed in the mirrors
#: that day, that bundle read, is under one thread's allowance, so it fits at
#: full width by construction; and the 81–92MiB shape needs a 10MB RST file
#: that no mirrored repository has (the largest here, ``docs/mcp-server.rst``,
#: is under 250KB on 2026-09-27). Pricing by that shape would cut the public
#: path to 3 threads (at 92MiB) for a shape without a source. What did change
#: because of this is :data:`_READ_POOL_CAP`; the root fix — bounding the read
#: at its source with a size probe before ``git show`` (#3433) — has landed in
#: ``get_file_at_commit``: a blob over ``max_size`` is refused from
#: ``git cat-file -s`` without being read (12MB: 22MiB peak before, 0 after,
#: re-measured on 2026-09-27), so the hold above is now only what a file
#: *under* the cap costs.
_PARSE_COST_BYTES = _PARSE_RSS_PER_INPUT_BYTE * MAX_FILE_SIZE_FOR_DISPLAY


class _ReadPoolSizing(NamedTuple):
    """What the read pool was sized to, and why — the why goes on the capacity line."""

    workers: int
    #: ``memory`` when the formula decided; ``floor`` or ``cap`` when a bound
    #: overrode it; ``fallback`` when no memory limit was readable.
    source: str
    detail: str


def _read_pool_size(memory_limit: int | None) -> _ReadPoolSizing:
    """How many read threads the memory budget allows, bounded below and above.

    ``(limit - baseline - margin) // cost_of_one_parse``: what is left after
    the process itself and its non-parse work, divided by what one largest
    allowed parse costs. On the production plan that is
    ``(512MiB - 92MiB - 64MiB) / 35.2MiB = 10``. The old pool was 12 on the same
    plan, from ``min(32, os.cpu_count() + 4)`` with ``os.cpu_count()``
    reporting the host's eight cores against a quota of half a core.

    Pure: takes the limit, returns the size and the arithmetic behind it. A
    limit of ``None`` means no finite limit was readable, and the answer is
    the floor — :data:`_READ_POOL_FLOOR` says why the fallback is the
    conservative end.
    """
    if memory_limit is None:
        return _ReadPoolSizing(
            _READ_POOL_FLOOR,
            "fallback",
            f"fallback {_READ_POOL_FLOOR}: no memory limit readable",
        )
    budget = memory_limit - _PROCESS_BASELINE_BYTES - _NON_PARSE_MARGIN_BYTES
    allowed = budget // _PARSE_COST_BYTES
    arithmetic = (
        f"({_mib(memory_limit)} - {_mib(_PROCESS_BASELINE_BYTES)} baseline - "
        f"{_mib(_NON_PARSE_MARGIN_BYTES)} margin) / {_mib(_PARSE_COST_BYTES)} "
        f"per parse = {allowed}"
    )
    if allowed < _READ_POOL_FLOOR:
        return _ReadPoolSizing(
            _READ_POOL_FLOOR, "floor", f"floor {_READ_POOL_FLOOR}: memory budget allowed {arithmetic}"
        )
    if allowed > _READ_POOL_CAP:
        return _ReadPoolSizing(
            _READ_POOL_CAP, "cap", f"cap {_READ_POOL_CAP}: memory budget allowed {arithmetic}"
        )
    return _ReadPoolSizing(int(allowed), "memory", f"sized from memory: {arithmetic}")


def _installed_width(pool: ThreadPoolExecutor) -> int | None:
    """The width the executor actually has — or ``None`` when this Python no longer exposes it.

    ``ThreadPoolExecutor._max_workers`` is private to CPython, and it is read
    on purpose (``state-record-without-state-change``: the capacity line
    describes the pool that exists, not the one that was requested). Private
    means it can go away. When it does, the answer here is ``None`` — not the
    requested width, which would be exactly the echo the line exists to avoid
    — and the callers print that they do not know, with a warning, instead of
    failing the startup of the service over a log line (#3433, SUGG-004).
    """
    return getattr(pool, "_max_workers", None)


def _width_label(pool: ThreadPoolExecutor, sizing: _ReadPoolSizing) -> str:
    """What the capacity line prints for the read pool: the installed width, or an honest "unreadable"."""
    width = _installed_width(pool)
    if width is not None:
        return str(width)
    return f"{sizing.workers} (requested; installed width unreadable)"


def _log_dispatch_capacity(
    read_pool: ThreadPoolExecutor, memory_display: str, sizing: _ReadPoolSizing
) -> None:
    """One line at startup naming the concurrency the dispatch model actually has.

    The number printed for the read pool is read off the executor that was
    installed — ``ThreadPoolExecutor._max_workers``, the attribute the pool
    sizes itself from (``concurrent/futures/thread.py``) — and not recomputed
    here. A line that computed its own number would describe the pool it
    expected rather than the pool that exists, and the two would part ways
    the day someone changed one of them; the previous version of this function
    did exactly that with ``min(32, os.cpu_count() + 4)``, which is why it is
    now handed the pool. ``os.cpu_count()`` and the affinity count stay on the
    line because the gap between them and the quota is the whole story of
    #3391, and the memory limit joins the CPU quota because it is now the
    number the pool is sized from.

    Every value is computed before the call rather than inside it, so a level
    guard or a deleted line takes the line and nothing else with it. And the
    private attribute is read through :func:`_installed_width`: should it
    vanish, the line says "unreadable" beside the requested width and a
    warning names the reason — a log line never fails the startup.
    """
    detected = os.cpu_count() or 1
    try:
        usable = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        usable = detected
    quota = _cpu_budget()
    if _installed_width(read_pool) is None:
        logger.warning(
            "mcp read pool width is not readable on this Python "
            "(ThreadPoolExecutor._max_workers is gone); the capacity line reports "
            "the requested width %d instead of the installed one",
            sizing.workers,
        )
    logger.info(
        "mcp dispatch capacity: read pool %s threads (%s; os.cpu_count=%d, "
        "usable=%d), write pool 1 thread, cpu quota %s, memory limit %s",
        _width_label(read_pool, sizing),
        sizing.detail,
        detected,
        usable,
        quota,
        memory_display,
    )


def attach_read_pool(app: Any) -> None:
    """Install the sized read pool as the loop's default executor at ASGI startup.

    ``asyncio.to_thread`` — where every read tool runs, see
    :func:`_offload_to_thread` — submits to the loop's default executor
    (``asyncio/threads.py`` ends in ``loop.run_in_executor(None, ...)``), so
    replacing that executor is what sizes the reads, with no change to the
    dispatch path. Two constraints decide where this happens, both read off
    CPython and the SDK rather than assumed:

    * ``loop.set_default_executor`` needs a running loop and accepts only a
      ``ThreadPoolExecutor`` — ``asyncio/base_events.py`` raises ``TypeError``
      for anything else. ``build_app`` runs at import, before uvicorn has a
      loop, so the call cannot live there.
    * ``FastMCP.streamable_http_app()`` builds its Starlette app with an
      explicit ``lifespan=`` (``mcp 1.28.1``), so Starlette's ``Router``
      ignores ``on_startup`` entirely and wrapping ``router.lifespan_context``
      is the only seam — the one
      :func:`~mcp_server.analytics.attach_shutdown_drain` already uses, and
      this wrapper has the same shape.

    The pool is built complete, in a local, and published by one assignment;
    its threads are spawned lazily by the executor under its own lock
    (``_adjust_thread_count``), which is the library's contract and not a
    guard of ours. The capacity line is emitted right here, from the pool that
    was installed, so the line and the state it describes cannot drift apart.

    **What this does not do.** It does not shut the pool down on lifespan
    exit: the default executor belongs to the loop, and uvicorn's
    ``asyncio.run`` ends with ``loop.shutdown_default_executor()``
    (``asyncio/runners.py``), which joins the workers with ``wait=True`` — so
    a read in flight finishes on a deploy, the property :data:`_WRITE_POOL`
    has. A second entry into the same lifespan on the same loop would install
    a second pool and leave the first idle until interpreter exit
    (``concurrent.futures.thread._python_exit`` wakes and joins it); that is
    not a production path and is not guarded. And when the app carries no
    lifespan at all, the executor is **not** replaced and reads keep CPython's
    default of ``min(32, os.cpu_count() + 4)`` — logged as a warning, because
    a pool sized from the host's core count is exactly what this function
    exists to remove.
    """
    router = getattr(app, "router", None)
    original = getattr(router, "lifespan_context", None)
    if original is None:
        logger.warning(
            "no lifespan on the ASGI app; the read pool was not installed and reads "
            "run on the loop's default executor, sized from os.cpu_count()"
        )
        return

    @contextlib.asynccontextmanager
    async def _lifespan_with_read_pool(scope_app: Any):
        loop = asyncio.get_running_loop()
        memory_limit, memory_display = _memory_limit()
        sizing = _read_pool_size(memory_limit)
        pool = ThreadPoolExecutor(max_workers=sizing.workers, thread_name_prefix="mcp-read")
        loop.set_default_executor(pool)
        _log_dispatch_capacity(pool, memory_display, sizing)
        if sizing.source == "fallback":
            # A narrower pool than the plan allows is a worse path, and a worse
            # path nobody reports is the one that stays. The capacity line says
            # the size; this says that it was not chosen.
            logger.warning(
                "mcp read pool fell back to %s threads: memory limit %s — reads are "
                "narrower than the plan allows until the cgroup limit is readable",
                _width_label(pool, sizing),
                memory_display,
            )
        async with original(scope_app) as state:
            yield state

    router.lifespan_context = _lifespan_with_read_pool


def _declares_write(annotations: Any) -> bool:
    """True unless a tool's annotations say it is read-only.

    **Fail-closed, and the phrasing is the whole point.** The protocol's default
    for a missing ``readOnlyHint`` is ``false`` — "If true, the tool does not
    modify its environment. Default: false" (``mcp/types.py``,
    ``ToolAnnotations``) — so an absent hint describes a tool that *may* modify.
    Reading an absent hint as read-only would drop the queue for the next write
    tool someone adds without the key: no error, no failing test, and nothing in
    the schema to show for it. The cost of erring the other way is a read tool
    that queues needlessly, which is slow and visible rather than silent.

    Derived from the annotation the tool already declares rather than from a
    list of tool names: a name list is a second place to keep in sync, and the
    tool added next week is exactly the one that would be missing from it.
    Accepts a dict or a ``ToolAnnotations``, because the SDK takes either.
    """
    if annotations is None:
        return True
    hint = (
        annotations.get("readOnlyHint")
        if isinstance(annotations, dict)
        else getattr(annotations, "readOnlyHint", None)
    )
    return hint is not True


def _annotations_of(args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    """The annotations of a registration, however they were passed.

    Every registration in this module passes ``annotations`` by keyword, but the
    SDK declares it as an ordinary parameter and accepts it positionally too.
    Reading only ``kwargs`` would let a positional call register a write tool
    with no queue, no error, and an identical schema — the same silent shape the
    rest of this file exists to remove. Binding against the SDK's real signature
    keeps the answer correct if a release inserts a parameter ahead of it.
    """
    try:
        bound = _ADD_TOOL_SIGNATURE.bind_partial(None, None, *args, **kwargs)
    except TypeError:
        return kwargs.get("annotations")
    return bound.arguments.get("annotations")


def _is_async_callable(obj: Any) -> bool:
    """Async in the same sense the SDK means it when it decides how to dispatch.

    Copied rather than imported: the SDK's version is private
    (``_is_async_callable`` in ``mcp/server/fastmcp/tools/base.py``, absent from
    ``__all__``), and importing a private name is a dependency on something
    nobody promised to keep. What keeps the copy honest is a test that asserts
    the two agree shape by shape, so an SDK change fails loudly instead of
    splitting the two definitions in silence.

    ``inspect.iscoroutinefunction`` alone is narrower: it does not recognise an
    object whose ``__call__`` is ``async def``. The SDK would dispatch such a
    tool with ``await`` while we had wrapped it as though it were sync.
    """
    while isinstance(obj, functools.partial):
        obj = obj.func
    # Kept expression-for-expression identical to the SDK's, because a test
    # asserts the two agree and a "tidier" rewrite is how they drift apart.
    # B004 reads ``getattr(obj, "__call__")`` as a callability test; here it
    # fetches the method so ``iscoroutinefunction`` can look at it, and the
    # callability test is the ``callable(obj)`` beside it.
    return inspect.iscoroutinefunction(obj) or (
        callable(obj)
        and inspect.iscoroutinefunction(getattr(obj, "__call__", None))  # noqa: B004
    )


def _log_write_timing(tool: str, waited: float, ran: float | None) -> None:
    """One line per write, splitting the wait for the queue from the work.

    The split is the point. A total duration cannot tell a slow save apart from
    a fast save that sat behind three others, and those two have different
    fixes: one is the write path, the other is :data:`_WRITE_POOL` being too
    narrow. Without this line the only signal is end-to-end duration from
    PostHog, which makes neither distinction and is off unless a token is set.

    ``ran`` is ``None`` for a write that was cancelled while still in the queue
    and therefore never started. **That case needs the line most and is the one
    a timer inside the body cannot produce**, because the body is what does the
    timing and it never runs: a queue deep enough that callers give up would
    otherwise be invisible in exactly the way this logging exists to prevent.

    **Why the ordinary case is ``info`` and not ``debug``.** The service
    configures logging at ``INFO`` (``mcp_server/app.py``, from ``LOG_LEVEL``),
    so a ``debug`` line is not quiet — it is *absent*, which is the failure this
    whole area was just fixed for. Against that, the volume cannot run away:
    one worker runs one write at a time, so this line is bounded by how many
    writes a minute one worker can finish — thirteen at the 4.3-4.9s p50 this
    was written against (before the 2026-09-16 move to Frankfurt; the service's
    logs since then show 0.012-1.993s, so the bound is higher now, and it is
    still one line per write, never more). And logging only the slow case would
    say when the wait is bad
    without ever saying what it normally is, which is the number any decision
    about the queue's width depends on.

    These go through the standard library logger like everything else in
    ``mcp_server``, which also keeps them clear of ``LOG_INFO_SAMPLE_RATE`` —
    that sampling is a ``structlog`` processor and applies to ``emit_event``
    records, not to these.

    Both numbers are measured by the caller and passed in already computed. They
    are deliberately not expressions inside the logging call: work that rides on
    a log line disappears the day someone removes the line or puts a level guard
    in front of it, and the failure then surfaces somewhere else entirely.
    """
    slow = waited >= _SLOW_WRITE_QUEUE_WAIT
    if ran is None:
        if slow:
            logger.warning(
                "mcp write %s waited %.2fs for the write queue and was cancelled before it ran",
                tool,
                waited,
            )
        else:
            logger.info(
                "mcp write %s: queued %.3fs, cancelled before it ran", tool, waited
            )
        return
    if slow:
        logger.warning(
            "mcp write %s waited %.2fs for the write queue, then ran %.2fs",
            tool,
            waited,
            ran,
        )
    else:
        logger.info("mcp write %s: queued %.3fs, ran %.3fs", tool, waited, ran)


def _offload_to_thread(fn: Any, *, serialize: bool = False) -> Any:
    """Wrap a sync tool body so it runs on a worker thread instead of the loop.

    **Why this exists (#3379).** Measured against ``mcp 1.28.1``:
    ``func_metadata.call_fn_with_arg_validation`` dispatches a tool with
    ``await fn(...)`` when it is a coroutine function and ``return fn(...)``
    otherwise — so every sync tool body ran **on the event loop**, and one slow
    call stalled every other session rather than only its own caller. The
    heaviest measured bodies are seconds long, which makes this a shared-outage
    class and not a slow request.

    **Why at registration and not in each tool body.** One rule needs one
    definition: a call site per tool is a chance per tool to forget, and the
    next tool would start life on the loop again. ``FastMCP.tool()`` funnels
    into ``add_tool`` (verified in the SDK), so wrapping there covers every tool
    that exists and every tool that will exist — and
    ``tests/test_mcp_to_thread.py`` asserts that *every* registered tool is a
    coroutine function, so a regression fails loudly instead of quietly running
    on the loop again.

    **Two destinations, not one.** A read goes to ``asyncio.to_thread`` and the
    loop's default executor, where several reads run at once — the pool
    :func:`attach_read_pool` installs at ASGI startup, sized from the memory
    quota (:func:`_read_pool_size`) rather than from the host's core count. A write
    goes to :data:`_WRITE_POOL` and its single worker, which is what keeps write
    bodies from interleaving and what hands them to the worker in the order they
    were sent. The reason writes do not simply take a lock on the shared
    executor is written at :data:`_WRITE_POOL`; the short version is that a
    writer blocked on a lock still holds a thread the readers need.

    **What survives the hop, measured and not assumed:**

    - ``functools.wraps`` keeps ``__wrapped__``, so ``inspect.signature`` — and
      with it the advertised input schema — is byte-identical to the unwrapped
      tool, ``Context`` injection included.
    - ``ctx.request_context`` is an **instance attribute** on the ``Context``
      object that ``FastMCP.call_tool`` builds on the loop, so it travels into
      the thread untouched.
    - ``get_access_token()`` reads ``auth_context_var``, a ``ContextVar``.
      ``asyncio.to_thread`` copies the current ``contextvars.Context`` for us
      (``asyncio/threads.py``); ``loop.run_in_executor`` does **not**
      (``asyncio/base_events.py``), which is why the write path copies it
      explicitly below. Verified both ways: without the copy,
      ``get_access_token()`` returns ``None`` inside the worker and
      ``require_admin`` / ``require_write`` stop seeing who is asking.

    **What this changes about concurrency, said out loud.** Running on the loop
    serialized every tool body, reads included: two calls from the same token
    could not interleave, because the first ran to completion before the second
    started. Reads can interleave now, and that is the intended result — the
    serialization was an accident of the bug rather than a design. Writes still
    cannot, because they share one worker; what they no longer have is the
    shared-outage cost of getting there.

    The read-then-write version pick in :meth:`Backend.save_file` (``U1``
    variation *b*: read, branch, write, with no CAS) is **not** made wrong by
    this change — the webapp and the bot already call ``save_code_snippet``
    concurrently under gunicorn, from processes this queue does not reach. It
    does stop being hidden from the MCP path. It is a pre-existing gap, out of
    scope here, and it wants its own fix rather than a thread model chosen to
    paper over it.

    **Thread-safety of what the bodies touch — what was checked, and what that
    does and does not cover.** Checked and clear: ``pymongo`` is thread-safe by
    contract and is the only driver on this path (no ``motor`` anywhere in
    ``mcp_server``), the module-level state in this file is read-only constants,
    there is no ``threading.local``, and the MCP service runs under uvicorn with
    no gevent monkey-patching.

    That sweep looked at module-level state. It did **not** look at the lazily
    built fields on the backend objects the bodies call into, and a review
    caught the gap: with reads now running side by side, every
    ``if self._x is None: self._x = ...`` in ``mcp_server/backend.py`` and
    ``mcp_server/repo_backend.py`` is reachable by two threads at once, where
    the event loop used to make the question impossible. Each was then read
    against ``lazy-init-guard-publish-order``: all publish the value before the
    guard (the guard *is* the value), so none can hand out a half-built object;
    two build something cheap enough to build twice and say so in place; two
    build something that touches Mongo and are locked. The details live next to
    each one rather than here, because that is where the next person changing
    them will be.

    Nothing outside ``mcp_server`` was swept the same way. ``get_mirror_service``
    was read because the read path reaches it directly, and it carries its own
    note; anything else a body reaches transitively has not been audited for
    this, and saying so is more useful than implying it has.

    An ``async def`` read tool is returned untouched: it is already off the
    blocking path, and wrapping it would add a pointless thread hop. An ``async
    def`` **write** tool is refused outright — see below.
    """
    if _is_async_callable(fn):
        if serialize:
            raise TypeError(
                f"{getattr(fn, '__name__', fn)!r} declares a write but is async. "
                "Write tools are serialized by running on a single-worker pool, "
                "which only orders sync bodies: an async body would hand the "
                "worker a coroutine and run on the loop, unserialized and "
                "unqueued, with nothing to show that it had. Make the body "
                "sync, or give the write path an async lock of its own."
            )
        return fn

    if not serialize:

        @functools.wraps(fn)
        async def _run_on_shared_pool(*args: Any, **kwargs: Any) -> Any:
            return await asyncio.to_thread(fn, *args, **kwargs)

        return _run_on_shared_pool

    tool_name = getattr(fn, "__name__", repr(fn))

    @functools.wraps(fn)
    async def _run_on_write_pool(*args: Any, **kwargs: Any) -> Any:
        submitted = time.perf_counter()

        def _timed() -> Any:
            started = time.perf_counter()
            waited = started - submitted
            try:
                return fn(*args, **kwargs)
            finally:
                ran = time.perf_counter() - started
                _log_write_timing(tool_name, waited, ran)

        loop = asyncio.get_running_loop()
        # ``loop.run_in_executor`` is ``wrap_future(executor.submit(...))`` and
        # nothing else (``asyncio/base_events.py``); submitting directly keeps a
        # handle on the ``concurrent.futures.Future``, which is the only
        # authoritative answer to "did this body run". It also takes positional
        # arguments only and does not carry the ``contextvars.Context`` across
        # the way ``to_thread`` does, so the copy is explicit and ``_timed``
        # closes over the call's own arguments.
        context = contextvars.copy_context()
        pending = _WRITE_POOL.submit(context.run, _timed)
        try:
            return await asyncio.wrap_future(pending, loop=loop)
        except asyncio.CancelledError:
            # ``cancelled()`` is true only when the cancellation reached the
            # work item before it started, which is the same state
            # ``_WorkItem.run`` checks before calling anything — so the body
            # definitely never ran and definitely never logged. Asking the
            # future rather than a flag set by the body is what keeps this from
            # claiming "cancelled before it ran" about a write that was already
            # running, and from printing a second line about one that was.
            if pending.cancelled():
                _log_write_timing(tool_name, time.perf_counter() - submitted, None)
            raise

    return _run_on_write_pool


def _refusal_result(refusal: dict[str, Any]) -> CallToolResult:
    """A rate-limit refusal as the whole ``CallToolResult`` — the one shape every tool can return.

    ``FastMCP.call_tool`` normally returns what the tool's own ``convert_result``
    built for its return type, and the low-level ``tools/call`` handler then
    validates structured content against the tool's ``outputSchema``: a bare
    content list for a tool that declares one becomes an ``isError`` result
    ("outputSchema defined but no structured output returned"). A
    ``CallToolResult`` is returned by that handler as it is
    (``if isinstance(results, types.CallToolResult): return
    types.ServerResult(results)`` — ``mcp/server/lowlevel/server.py``, mcp
    1.28.1), so it serves a ``dict`` tool, a typed tool and an unknown name
    alike. Until the seven-PR review (SUGG-009) the refusal went through the
    refused tool's ``convert_result``, which turned the throttle of a tool
    annotated ``-> list[str]`` into a ``pydantic.ValidationError`` exactly when
    it fired, and an unknown name into the SDK's unknown-tool error.

    The text is built the way ``_convert_to_content`` builds it for a ``dict``
    (``mcp/server/fastmcp/utilities/func_metadata.py``:
    ``pydantic_core.to_json(result, fallback=str, indent=2)``), so the client
    reads the same block a body's own refusal produces. ``isError`` stays
    ``False``: a refusal is a regular protocol answer, not a server incident —
    the rule ``docs/mcp-server.rst`` states for every refusal.
    """
    text = pydantic_core.to_json(refusal, fallback=str, indent=2).decode()
    return CallToolResult(content=[TextContent(type="text", text=text)], isError=False)


#: ההפניה של סירוב הרשת (``AdminAwareFastMCP._within_declared_size``). כללית בכוונה:
#: הרשת אינה יודעת מה הכלי מחזיר, וכל כלי שמצהיר על תקרה נושא הפניה משלו בסירוב
#: שלו — זו נשלחת רק כשהכלי לא תפס את החריגה בעצמו, כלומר כשיש בו באג.
_NET_HINT = (
    "This answer is larger than this tool declares it ever returns. Ask for less — a "
    "line range, a smaller page (per_page), fewer results (max_results) or less context."
)


def _log_fits(name: str, arguments: Any, fits: list[answer_fit.Fit]) -> None:
    """One INFO line per call whose answer was cut or refused to fit its budget (review of #3492, SUGG-004).

    Without it nobody could tell whether ``OUTPUT_BYTE_BUDGET`` is too narrow for a
    common workflow except from agents complaining. Only ``answer_too_large`` and
    ``byte_budget`` cuts are recorded (``answer_fit.too_large``, ``answer_fit.cut``),
    so an answer that fits leaves no line. The line carries the tool, the argument
    **names** and the numbers — never an argument's value or the answer (K13): a
    value can be a file name, a query or a note's text. ``answer_size_fit`` is its
    fixed marker, next to the net's ``answer_size_net``. The standard library
    logger, like the rest of ``mcp_server`` — not ``emit_event``, whose sampling
    does not apply here. Every value is computed before the call, so nothing
    rides on the log line itself.
    """
    names = ", ".join(sorted(str(key) for key in arguments)) if isinstance(arguments, dict) else ""
    summary = answer_fit.format_fits(fits)
    logger.info("answer_size_fit: %s args=[%s] %s", name, names, summary)


def _sent_bytes(result: Any) -> int | None:
    """כמה בתים יוצאים ללקוח על ``result`` — מה ש-``FastMCP.call_tool`` החזיר — או ``None``.

    הצורות הן אלה שה-handler של ``tools/call`` מקבל (``Server.call_tool`` ב-
    ``mcp/server/lowlevel/server.py``, mcp 1.28.1): ``CallToolResult`` כמו שהוא;
    זוג ``(תוכן, structured)``; ``dict`` לבדו — שה-handler הופך לבלוק טקסט של
    ``json.dumps(results, indent=2)`` **ועוד** ``structuredContent``; ורצף של בלוקי
    תוכן. **כל** הבלוקים נספרים, לא רק הראשון ולא רק טקסט: בלוק טקסט בבתי ה-UTF-8
    שלו — הטקסט שהלקוח מונה בו תווים, ובתים הם חסם עליון עליהם — ובלוק מסוג אחר
    ו-``structuredContent`` בגודל ה-JSON שלהם. כל אחד מאלה הוא חלק ממה שנשלח.

    ``None`` — צורה שאינה אחת מאלה (למשל ``CreateTaskResult``). הרשת אינה מנחשת את
    גודלה, ומסרבת (fail-closed): כלי שמצהיר על תקרה ומחזיר משהו שאי אפשר למדוד לא
    יכול להבטיח אותה.
    """
    structured: Any = None
    if isinstance(result, CallToolResult):
        blocks, structured = result.content, result.structuredContent
    elif isinstance(result, tuple) and len(result) == 2:
        blocks, structured = result
    elif isinstance(result, dict):
        blocks = [TextContent(type="text", text=json.dumps(result, indent=2))]
        structured = result
    elif isinstance(result, (list, tuple)):
        blocks = result
    else:
        return None
    total = 0
    for block in blocks:
        if isinstance(block, TextContent):
            total += len(block.text.encode("utf-8"))
        elif isinstance(block, BaseModel):
            total += len(answer_size.wire_json(block.model_dump(mode="json", by_alias=True)))
        else:
            return None
    if structured is not None:
        total += len(answer_size.wire_json(structured))
    return total


# ---------------------------------------------------------------------------
# String arguments reach the tool as they were sent (#3471).
#
# Before validation, the SDK runs ``FuncMetadata.pre_parse_json``
# (``mcp/server/fastmcp/utilities/func_metadata.py``, read from the installed
# ``mcp 1.28.1``) over the arguments. For every argument that is a string and
# whose field annotation is not **exactly** ``str``, it tries ``json.loads``;
# a result that is a ``str``, ``int`` or ``float`` is thrown away and the
# string kept, and anything else **replaces** the string. It exists for Claude
# Desktop, which sends lists and objects as JSON text. On a parameter that is
# free text and may be omitted — ``str | None`` — it is the bug: ``"null"``
# became ``None``, that is "not sent", so ``query="null"`` returned the whole
# file with no sign that anything happened, and ``"[1, 2]"`` or ``'{"a": 1}'``
# became a list or a dict that validation then refused as "not a string".
# Measured through ``call_tool`` on 28 parameters of 13 tools (``c11d428``);
# the issue has the list, and ``tests/test_mcp_pre_parse_json.py`` walks the
# registered tools rather than that list.
#
# Same class as ``StrictInt`` (#3316): a conversion at the boundary, before
# validation, that ``isinstance`` inside the tool can never see. (``toc`` was a
# ``StrictBool`` from #3470 until #3472, and was put back to a plain ``bool``: for
# a flag the conversion reads what the caller meant, and the pre-parse below keeps
# ``"true"`` a string — see the comment above ``StrictInt`` in ``handlers.py``.)
# The check that makes the decision was read unchanged in the newest releases of
# both lines, ``mcp 1.30.0`` and ``mcp 2.2.0`` (2026-09-29), so an upgrade does
# not remove the need for this. In 2.x the module moved to
# ``mcp.server.mcpserver``, and the import at the top of this file then fails
# loudly rather than quietly bringing the bug back.
# ---------------------------------------------------------------------------

#: The alternatives a string may sit beside and still reach the tool as sent.
#: For ``int``, ``float`` and ``bool`` nothing is lost by skipping the parse: a
#: parse that yields one of them is the case the SDK already throws away
#: (``bool`` is an ``int``). ``None`` is the one that must never be produced
#: from a string — it is this bug.
_SCALAR_MEMBERS = (NoneType, int, float, bool)

#: What the pre-parse exists to produce from a string: the origin of a generic
#: alias such as ``list[int]``, or the bare class. A model counts too — it is
#: validated from the dict the pre-parse makes out of a JSON object.
_PARSED_CONTAINERS = (list, dict, tuple, set, frozenset)


def _union_members(annotation: Any) -> tuple[Any, ...]:
    """The top-level alternatives of an annotation, with ``Annotated`` peeled off.

    Top level only, because that is the only level ``pre_parse_json`` acts on:
    it replaces the whole value or leaves it alone, so the ``Any`` inside
    ``list[Any]`` is the list's business and not this rule's. Both spellings of
    a union are handled — ``typing.Union`` (``Optional[X]``) and
    ``types.UnionType`` (``X | None``) — and an ``Annotated`` inside a union
    (``StrictLines | None``) is peeled as well.
    """
    origin = get_origin(annotation)
    if origin is Annotated:
        return _union_members(get_args(annotation)[0])
    if origin is Union or origin is UnionType:
        return tuple(member for arg in get_args(annotation) for member in _union_members(arg))
    return (annotation,)


def _is_parsed_container(member: Any) -> bool:
    """True for a member the pre-parse is there to build out of JSON text."""
    origin = get_origin(member) or member
    if origin in _PARSED_CONTAINERS:
        return True
    return isinstance(origin, type) and issubclass(origin, BaseModel)


class _UndecidedParameter(Exception):
    """A parameter shape the string-argument rule refuses to decide; the message says why."""


def _keeps_raw_string(annotation: Any) -> bool:
    """Whether a string sent to a parameter so annotated must reach the tool as sent.

    ``True``: skip the pre-parse for it. ``False``: leave the SDK's pre-parse in
    place. Every shape gets an explicit answer, and a shape without a right one
    raises :class:`_UndecidedParameter` with the reason, which the registration
    turns into a ``TypeError`` — refused rather than guessed:

    * ``str``, alone or beside ``None``, ``int``, ``float`` or ``bool`` —
      ``True``. Only the string alternative can take a string, so the string
      is what the caller meant.
    * no ``str`` at all — ``False``. ``lines: StrictLines | None`` and
      ``items: list[Any]`` are exactly what the pre-parse is for: a list that
      arrives as JSON text must still become a list.
    * ``Any`` or ``object`` — refused: it takes a string and everything the
      pre-parse builds out of one, so either answer is wrong for some caller.
    * ``str`` beside a list, dict, tuple, set or model — refused, for the same
      reason spelled out: skipping breaks a value sent as JSON text, parsing
      brings #3471 back. Whoever adds such a parameter decides then, with a
      test.
    * a member none of the above names — refused. ``Literal``, an ``Enum``, a
      ``str`` subclass or ``datetime`` each take some strings, and which of
      them the pre-parse turns into something else is a question for that type,
      not one to answer here by default. None of the registered tools has one
      (checked 2026-09-29).

    ``Any`` would be refused by the last rule too; it has its own, first,
    because it is refused by decision and not for being unknown — relaxing the
    last rule one day must not quietly start parsing it.
    """
    members = _union_members(annotation)
    for member in members:
        if member is Any or member is object:
            raise _UndecidedParameter(
                "takes a string and everything the pre-parse builds out of one"
            )
    others = [member for member in members if member is not str]
    for member in others:
        if member not in _SCALAR_MEMBERS and not _is_parsed_container(member):
            raise _UndecidedParameter(f"{member!r} is not a shape this rule decides")
    if len(others) == len(members):
        return False
    for member in others:
        if _is_parsed_container(member):
            raise _UndecidedParameter(
                f"str beside {member!r}, which the pre-parse builds out of JSON "
                "text: skipping breaks a value sent that way, parsing brings "
                "#3471 back"
            )
    return True


def _raw_string_keys(arg_model: type[BaseModel]) -> tuple[frozenset[str], list[str]]:
    """The argument keys whose strings reach the tool as sent, and what was refused.

    Read from ``arg_model.model_fields`` — the same ``FieldInfo.annotation``
    that ``pre_parse_json`` reads, so the decision is derived from what the tool
    already declares rather than from a list of parameter names. Keys are the
    field name **and** its alias, because the pre-parse maps both: the SDK
    renames a parameter that shadows a ``BaseModel`` method (``json`` becomes
    the field ``field_json``, aliased ``json``), and the alias is what the
    caller sends. Every refusal is collected before returning, so one error
    names every parameter of the tool that needs a decision.
    """
    keys: set[str] = set()
    refused: list[str] = []
    for field_name, field_info in arg_model.model_fields.items():
        try:
            keep = _keeps_raw_string(field_info.annotation)
        except _UndecidedParameter as undecided:
            name = field_info.alias or field_name
            refused.append(f"{name}: {field_info.annotation!r} ({undecided})")
            continue
        if keep:
            keys.add(field_name)
            if field_info.alias:
                keys.add(field_info.alias)
    return frozenset(keys), refused


#: The model settings that change **which name** a field is read by. With none of them set
#: — the SDK sets none (``ArgModelBase.model_config`` is ``arbitrary_types_allowed`` only,
#: ``mcp 1.28.1``) — pydantic reads a field by its validation alias when it has one and by
#: its field name otherwise (``ConfigDict.validate_by_alias`` / ``validate_by_name``,
#: ``pydantic/config.py``, 2.12.3). A model that sets one of them is refused at
#: registration rather than guessed at (:func:`_accepted_names`).
_NAME_SETTINGS = ("validate_by_name", "populate_by_name", "validate_by_alias")


def _accepted_names(arg_model: type[BaseModel]) -> tuple[frozenset[str], list[str]]:
    """The argument names the tool's model **reads** — and what could not be decided (#3484).

    A key outside this set is dropped by validation without a word (``extra`` is
    pydantic's default ``"ignore"`` on the SDK's ``ArgModelBase``), which is the bug
    ``AdminAwareFastMCP.call_tool`` refuses. So the set is what validation reads, not
    what is merely declared: a field's ``validation_alias`` when it has one, its field
    name otherwise. **Not both.** The SDK renames a parameter that shadows a
    ``BaseModel`` method (``json`` becomes the field ``field_json``, aliased ``json``),
    and pydantic then reads ``json`` only: ``field_json`` sent is dropped like any
    typo (measured, pydantic 2.12.3). :func:`_raw_string_keys` keeps both because
    ``pre_parse_json`` maps both; here that would let ``field_json`` through and lose it.

    Read from ``arg_model.model_fields``, like :func:`_raw_string_keys`, and refused
    rather than guessed — the same answer that function gives — for a field whose
    validation alias is an ``AliasPath`` or ``AliasChoices`` (it reads a path or one of
    several names, not one name) and for a model that sets any of
    :data:`_NAME_SETTINGS`. No registered tool has either (checked 2026-12-07).
    """
    config = arg_model.model_config
    settings = [name for name in _NAME_SETTINGS if name in config]
    if settings:
        return frozenset(), [f"the model sets {', '.join(settings)}"]
    names: set[str] = set()
    refused: list[str] = []
    for field_name, field_info in arg_model.model_fields.items():
        alias = field_info.validation_alias
        if alias is None:
            names.add(field_name)
        elif isinstance(alias, str):
            names.add(alias)
        else:
            refused.append(f"{field_name}: validation alias {alias!r}")
    return frozenset(names), refused


class _RawStringMetadata(FuncMetadata):
    """The tool's argument metadata as ``AdminAwareFastMCP.add_tool`` builds it.

    **Its pre-parse hands the string parameters over untouched** (#3471).
    Everything else is the SDK's: validation, the call, the result conversion,
    and the pre-parse itself for every other key — which is what keeps a list
    sent as JSON text working for ``lines`` and ``items``. The held keys are
    taken out **before** the SDK's pre-parse runs rather than restored after it,
    so a large text argument (a note body, say) is never run through
    ``json.loads`` at all.

    **And it carries the names the tool takes** (#3484): ``accepted_keys``, what
    validation reads (:func:`_accepted_names`), against which
    ``AdminAwareFastMCP.call_tool`` refuses a stray argument before the body runs;
    and ``advertised_names``, the property names of the tool's schema in its order,
    which that refusal returns as ``allowed``. Both are fixed at registration and
    neither has a default, so metadata built without them does not exist. A name in
    ``STALE_SCHEMA_ARGUMENTS`` (``analytics.py``) that the tool does not take is the
    one kind of foreign key call_tool lets through, and it is dropped here, before validation —
    by this rule and not by pydantic's default for an unknown key. It is dropped
    here and not in ``call_tool`` because this runs **below** the PostHog wrapper
    on ``ToolManager.call_tool``: that wrapper still sees the call as the client sent
    it, and is what reads ``context`` the day that option is turned back on.

    It relies on ``FuncMetadata.call_fn_with_arg_validation`` calling
    ``self.pre_parse_json`` (``mcp 1.28.1``). A release that stops calling it
    would bring the bug back without an error, so that is pinned by a test that
    counts the calls, next to the one that compares the pinned version with the
    installed one (``tests/test_mcp_pre_parse_json.py``).
    """

    raw_string_keys: frozenset[str] = frozenset()
    accepted_keys: frozenset[str]
    advertised_names: tuple[str, ...]

    def pre_parse_json(self, data: dict[str, Any]) -> dict[str, Any]:
        data = {key: value for key, value in data.items()
                if key in self.accepted_keys or key not in STALE_SCHEMA_ARGUMENTS}
        held = {key: value for key, value in data.items() if key in self.raw_string_keys}
        rest = {key: value for key, value in data.items() if key not in held}
        parsed = super().pre_parse_json(rest)
        parsed.update(held)
        return parsed


#: The longest argument name a refusal repeats back, in characters. **Twice the longest
#: parameter name of any registered tool** — ``expected_unicode_escapes``, 24 characters,
#: measured 2026-12-07 over the 38 tools ``build_mcp`` registers — so a misspelling of any
#: real name, even a long one, is shown. A name is a key
#: of the arguments object, which is input like any other: without a ceiling a key of
#: 300,000 characters would travel back whole in the answer and into the log line (the
#: same ground as ``ref`` in #3626). Past it the name is **counted, not cut**
#: (``parameters_not_shown``): a cut name is a different name. A test derives the longest
#: registered name and fails when it outgrows half of this.
MAX_ECHOED_NAME_CHARS = 48
#: How many argument names one refusal repeats back. **Twice the most parameters any
#: registered tool takes** — ``codekeeper_get_file``, 12, measured with the number above —
#: so a client that misspelled every parameter of the widest tool sees every name. The
#: rest are counted, the same way and for the same reason; the same test holds this one
#: to the registered tools.
MAX_ECHOED_NAMES = 24
#: The shape of a name a refusal repeats back: an identifier, ASCII only — the shape of
#: every registered parameter name. Anything else (a space, a newline, a quote, a letter
#: outside ASCII) is not a misspelled parameter, and is counted like a name too long.
_ECHOABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
#: How close a name must be to one in ``allowed`` to be offered as ``did_you_mean`` —
#: ``difflib.SequenceMatcher.ratio``, 0 to 1. **Measured, 2026-12-07:** the misspellings
#: an agent makes sit at 0.78 and above (``secton`` → ``section`` 0.92, ``file_nmae`` →
#: ``file_name`` 0.89, ``linse`` → ``lines`` 0.80, ``expected_sha256`` →
#: ``expected_content_sha256`` 0.79), and the neighbours that are not what was meant sit
#: below 0.75: ``outline`` sent to ``codekeeper_get_file`` is 0.67 from ``lines``, where
#: the map it meant is ``toc``. difflib's own default, 0.6, would offer that one. A
#: missing suggestion costs nothing — ``allowed`` is always there; a wrong one sends the
#: agent to the wrong parameter.
_SUGGESTION_CUTOFF = 0.75
_UNKNOWN_PARAMETER_HINT = (
    "This tool does not take the arguments named in parameters, so the call was refused "
    "before the tool ran: nothing was read or written, and an argument meant as a check "
    "(an expected hash or count, say) checked nothing. Send the call again with names "
    "from allowed only."
)


def _echoable(key: Any) -> bool:
    """Whether a refusal may repeat this argument name back: a short identifier, not a secret.

    The type first (U3): the arguments of a ``tools/call`` are a JSON object, so every
    key is a string there, but :meth:`AdminAwareFastMCP.call_tool` is also called
    directly. The length before the pattern, so a long key is never scanned.

    **And not shaped like a credential** (K13): an AWS key, a ``ghp_`` or ``ckmcp_``
    token is an identifier of fewer than :data:`MAX_ECHOED_NAME_CHARS` characters, so
    the shape alone would put one sent as a key into the log line. The test is the one
    pattern list the server already redacts with (:func:`~mcp_server.redaction.redact_secrets`,
    shared with the primer and the PostHog gate) — a name it would change is counted,
    not shown, and not redacted into ``***REDACTED***``, which is not a name.
    """
    return (isinstance(key, str) and len(key) <= MAX_ECHOED_NAME_CHARS
            and _ECHOABLE_NAME.fullmatch(key) is not None
            and redact_secrets(key) == key)


def _unknown_parameter_refusal(
    name: str, unknown: list[Any], allowed: tuple[str, ...]
) -> dict[str, Any]:
    """The ``unknown_parameter`` refusal for a call to ``name`` carrying ``unknown`` (#3484).

    **Names only, never a value** — a value can be a file's content; and a name only in
    the bounded shape (:func:`_echoable`, :data:`MAX_ECHOED_NAMES`), the rest counted in
    ``parameters_not_shown``, which is present only when it is not zero. ``did_you_mean``
    maps a shown name to the closest one in ``allowed`` when one is close enough
    (:data:`_SUGGESTION_CUTOFF`), and is present only when some name has one. difflib
    runs on shown names only, so its work is bounded by the same two ceilings.

    Logs one INFO line with the fixed marker ``unknown_parameter_refused``, the tool and
    the shown names — the same bounded names, never a value. The refusal is decided
    above the PostHog wrapper, so PostHog never sees it, and this line is how anyone
    learns after a deploy that a real client is being refused — say, for a name an old
    tool list still sends, which then belongs in ``STALE_SCHEMA_ARGUMENTS``. Its volume
    is held by the rate limit: every refusal is charged first, except in the batch
    branch, which only the admin reaches.
    """
    shown = [key for key in unknown if _echoable(key)][:MAX_ECHOED_NAMES]
    not_shown = len(unknown) - len(shown)
    refusal: dict[str, Any] = {
        "ok": False, "error": handlers.UNKNOWN_PARAMETER, "parameters": shown,
    }
    suggestions = {}
    for key in shown:
        close = difflib.get_close_matches(key, allowed, n=1, cutoff=_SUGGESTION_CUTOFF)
        if close:
            suggestions[key] = close[0]
    if suggestions:
        refusal["did_you_mean"] = suggestions
    if not_shown:
        refusal["parameters_not_shown"] = not_shown
    refusal["allowed"] = list(allowed)
    refusal["hint"] = _UNKNOWN_PARAMETER_HINT
    logger.info("unknown_parameter_refused: %s names=[%s] not_shown=%d",
                name, ", ".join(shown), not_shown)
    return refusal


class AdminAwareFastMCP(FastMCP):
    """FastMCP that hides the admin-only tools from non-admin tools/list, keeps
    every tool body off the event loop, hands a string argument to the tool
    as it was sent (#3471), and refuses an argument the tool does not take
    instead of dropping it (#3484).

    The SDK's tools/list is static (one ToolManager), but the auth context IS
    available inside the handler, so we filter per request. Fail-closed: any
    doubt (no request context, unauthenticated, lookup error) ⇒ non-admin view.
    """

    def __init__(
        self, *args: Any, tool_rate_limiter: ToolRateLimiter | None = None, **kwargs: Any
    ) -> None:
        # Set before ``super().__init__`` so the attribute exists whatever the
        # SDK's constructor does; ``call_tool`` below reads it on every call.
        # ``is None`` and not ``or``: ``ToolRateLimiter(0)`` is the documented
        # kill switch, and ``or`` kept it only because the class defines neither
        # ``__bool__`` nor ``__len__`` — the first one added would have swapped a
        # switched-off limiter for the ``DEFAULT_RATE_LIMIT_PER_MINUTE`` default
        # in silence (K12 §3).
        if tool_rate_limiter is None:
            tool_rate_limiter = ToolRateLimiter(DEFAULT_RATE_LIMIT_PER_MINUTE)
        self._tool_rate_limiter = tool_rate_limiter
        super().__init__(*args, **kwargs)

    def add_tool(self, fn: Any, *args: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        """Register a tool, moving a sync body onto a worker thread first.

        Both registration paths land here — ``@mcp.tool(...)`` builds a
        decorator that calls ``self.add_tool``, and ``mcp.add_tool(...)`` is
        called directly — so this is the single place where the guarantee is
        made. ``*args``/``**kwargs`` pass through untouched so that a new
        keyword in a future SDK release does not need a change here.

        A tool whose annotations do not say it is read-only is routed to
        :data:`_WRITE_POOL` instead of the shared executor, so the write path
        keeps the one-at-a-time ordering it had while it lived on the event
        loop. The annotations are read through :func:`_annotations_of` rather
        than straight out of ``kwargs``, because the SDK accepts them
        positionally as well.

        **The second guarantee made here: string arguments are not parsed as
        JSON** (#3471). The SDK builds the tool's argument model inside
        ``super().add_tool``, so the rule runs on the tool that call created —
        found as the name that was not registered before it, so the SDK's own
        naming (``name`` or the function's ``__name__``) is not re-derived
        here, and a duplicate name, which the SDK answers by keeping the tool
        it already has, adds nothing to process. See
        :meth:`_keep_string_arguments_raw`.

        **The same swap fixes the names the tool takes** (#3484): what validation
        reads, against which :meth:`call_tool` refuses a stray argument, and what the
        tool's schema advertises, which that refusal names. Built once, here, from
        the argument model the SDK just built — not derived again on every call, and
        not a list typed beside the tool.
        """
        serialize = _declares_write(_annotations_of(args, kwargs))
        known = {tool.name for tool in self._tool_manager.list_tools()}
        registered = super().add_tool(_offload_to_thread(fn, serialize=serialize), *args, **kwargs)
        for tool in self._tool_manager.list_tools():
            if tool.name not in known:
                self._keep_string_arguments_raw(tool)
                self._check_declared_size(tool)
        return registered

    def _check_declared_size(self, tool: Tool) -> None:
        """**The third guarantee made at registration: a declared answer ceiling is one the client honours.**

        A tool declares its ceiling in ``meta`` (``answer_size.declared_size_meta``),
        and ``FastMCP.list_tools`` sends that ``meta`` as the tool's ``_meta``
        (mcp 1.28.1). Claude Code reads ``_meta["anthropic/maxResultSizeChars"]``
        "up to a hard ceiling of 500,000 characters" (code.claude.com/docs/en/mcp.md,
        read 2026-09-29). A value it cannot use — not an ``int``, a ``bool`` (an
        ``int`` to Python, not a number to anyone reading it), zero or less, or past
        that ceiling — would be a promise the client does not keep, while the net
        in :meth:`_within_declared_size` holds the tool to it. So the server does
        not start with one: the tool is removed and a ``TypeError`` names it, the
        same answer :meth:`_keep_string_arguments_raw` gives.
        """
        meta = tool.meta or {}
        if answer_size.DECLARED_SIZE_KEY not in meta:
            return
        value = meta[answer_size.DECLARED_SIZE_KEY]
        if (isinstance(value, bool) or not isinstance(value, int)
                or not 0 < value <= answer_size.CLIENT_CEILING_CHARS):
            self.remove_tool(tool.name)
            raise TypeError(
                f"{tool.name!r}: {answer_size.DECLARED_SIZE_KEY} must be an int in "
                f"1..{answer_size.CLIENT_CEILING_CHARS}, got {value!r}. Declare it with "
                "answer_size.declared_size_meta()."
            )

    def _keep_string_arguments_raw(self, tool: Tool) -> None:
        """Swap the tool's argument metadata for one that skips the pre-parse on strings.

        The new metadata also carries the names the tool takes (:class:`_RawStringMetadata`,
        #3484) — read off the same argument model, in the same pass.

        Three refusals, all a ``TypeError`` at registration — the same answer
        :func:`_offload_to_thread` gives an async write tool, because each is
        a server that would otherwise start and quietly do the wrong thing:

        * a parameter :func:`_keeps_raw_string` does not decide;
        * a field or model whose accepted name :func:`_accepted_names` does not
          decide — the refusal of a stray argument would otherwise rest on a
          guess about which names validation reads;
        * metadata that is not exactly ``FuncMetadata``. The swap copies that
          class's fields into :class:`_RawStringMetadata`; a subclass the SDK
          started using would lose its own behaviour in the copy, with nothing
          to show for it.

        The refused tool is removed before raising, so a caller that catches
        the error is left with the tool **not** registered — as it is when the
        refusal comes from :func:`_offload_to_thread`, which runs before the SDK
        ever sees the tool.
        """
        metadata = tool.fn_metadata
        if type(metadata) is not FuncMetadata:
            self.remove_tool(tool.name)
            raise TypeError(
                f"{tool.name!r}: the SDK built its argument metadata as "
                f"{type(metadata).__name__}, not FuncMetadata. The string-argument "
                "rule copies FuncMetadata's fields into a subclass of it, and would "
                "drop whatever that class adds. Read the new class before "
                "extending the rule to it (#3471)."
            )
        keys, refused = _raw_string_keys(metadata.arg_model)
        if refused:
            self.remove_tool(tool.name)
            raise TypeError(
                f"{tool.name!r}: cannot decide whether a string sent to "
                f"{'; '.join(refused)} must reach the tool as sent or be parsed "
                "as JSON first. Declare the parameter as text (str, optionally "
                "with None, int, float or bool), or without str (a list sent as "
                "JSON text is then still parsed), or extend _keeps_raw_string "
                "with a test that decides this shape (#3471)."
            )
        accepted, undecided = _accepted_names(metadata.arg_model)
        if undecided:
            self.remove_tool(tool.name)
            raise TypeError(
                f"{tool.name!r}: cannot tell which argument name validation reads for "
                f"{'; '.join(undecided)}. A stray argument is refused against those "
                "names, so they are not guessed: give the parameter one plain name, or "
                "extend _accepted_names with a test that decides this shape (#3484)."
            )
        tool.fn_metadata = _RawStringMetadata(
            **{name: getattr(metadata, name) for name in FuncMetadata.model_fields},
            raw_string_keys=keys,
            accepted_keys=accepted,
            advertised_names=tuple(tool.parameters.get("properties") or ()),
        )

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:  # type: ignore[override]
        """Decide the per-identity rate limit here, and nowhere else (#3431).

        The SDK registers this method as the low-level ``tools/call`` handler
        (``FastMCP._setup_handlers`` — ``self._mcp_server.call_tool(...)(self.call_tool)``,
        mcp 1.28.1), so every tool call passes through it: sync bodies before
        they are handed to a worker, async bodies before they run on the loop.
        A refused call therefore costs no thread. And the registered functions
        stay exactly what ``add_tool`` built — the routing tests read
        ``fn.__code__.co_name`` off them, which an outer wrapper would hide.

        The refusal is a whole ``CallToolResult`` (:func:`_refusal_result`), so
        the client sees the same text block a body's own refusal has
        (``{"ok": false, "error": ...}``), whatever the tool's return type is
        and whether or not the name exists — the budget is charged before the
        name is looked up, so an identity over budget cannot probe tool names
        for free.

        **``codekeeper_read_batch`` weighs as many calls as it has items**
        (``mcp_server/read_batch.py``), and three things about it happen here:

        * **The moment the call arrived is recorded first**, before the limiter
          and before the wait for a read thread, and handed to the body through
          :data:`read_batch.ENTERED_AT` — the batch deadline is measured from
          it, because the client's clock started then too.
        * **The empty list, the item cap and a top-level argument the tool does
          not take are refused before the weighing**, so a request that could
          never pass hears why (``missing_items``, ``too_many_items``,
          ``unknown_parameter`` — the last checked first: the names of a call
          before the value of one of them) instead of ``rate_limited`` with a
          wait that would not help. Only for an admin: anyone else is
          charged one call and refused by the body's ``require_admin``, without
          learning the cap or the parameters of a tool they cannot see.
        * **The weight is all or nothing** (``RateLimiter.check_rate_limit``): a
          batch that does not fit whole is refused before any of it is read.

        **An argument the tool does not take is refused here, before the body runs**
        (#3484, :meth:`_refuse_unknown_arguments`) — after the limiter, so a refusal
        costs a unit like any call and an identity over its budget cannot probe for
        free; for the batch, in its branch before the weighing, as the list above
        says. This is the seam that knows the tool, the argument names
        and the caller, it runs no thread, no write queue and no database read, and
        it is **above** the PostHog wrapper on ``ToolManager.call_tool``: a refused call
        is not captured there, so it carries no ``ck_read_mode`` of a read that never
        happened.

        No units come back for items the batch did not read (``unread``). That
        case is rare — the review round that created the tool fits well inside
        both the byte budget and the deadline, measured in production and by
        ``scripts/measure_read_batch.py``; the numbers live in
        ``docs/mcp-server-retrieval.rst`` (``codekeeper_read_batch``) — and a refund would
        be a second mechanism with nothing today to justify it.

        **Whatever the body returns passes :meth:`_within_declared_size` last**, on
        both branches — the net that holds a tool to the answer ceiling it
        declared. A rate-limit refusal does not: it is built here, not by a tool.

        **And what the body cut or refused to fit its answer is logged here**
        (:func:`_log_fits`): the body runs inside ``answer_fit.recording``, and
        ``answer_too_large`` and every ``byte_budget`` cut write to it — from the
        worker thread too, because ``asyncio.to_thread`` copies the context and the
        list in it is the same object in both copies. This is the one place that
        knows both the tool's name and its argument names. **Only what reached the
        client is in it** (the rule beside ``answer_fit.attempt``): the body runs in
        an attempt of its own, kept only when the net lets its answer through; when
        the net replaces it, what the body cut went nowhere, and the net's own
        refusal is what the line reports (next to its ``answer_size_net`` WARNING).
        """
        entered_at = read_batch.clock() if name == read_batch.TOOL_NAME else None
        user_id = self._caller_identity()
        weight = 1
        if entered_at is not None and user_id is not None and is_admin_user(user_id):
            refused = self._refuse_unknown_arguments(name, arguments, user_id)
            if refused is not None:
                return refused
            items = arguments.get("items") if isinstance(arguments, dict) else None
            refusal = read_batch.refuse_items(items, cap=self.batch_item_cap())
            if refusal is not None:
                return _refusal_result(refusal)
            weight = read_batch.weight_of(items)
        if user_id is not None:
            refusal = await self._tool_rate_limiter.admit(user_id, weight=weight)
            if refusal is not None:
                return _refusal_result(refusal)
        if entered_at is None:
            # The batch is screened in its branch above — or, for anyone who is not
            # the admin, left to the body's ``require_admin``, as every admin tool is.
            refused = self._refuse_unknown_arguments(name, arguments, user_id)
            if refused is not None:
                return refused
        with answer_fit.recording() as fits:
            with answer_fit.attempt() as body:
                if entered_at is None:
                    result = await super().call_tool(name, arguments)
                else:
                    token = read_batch.ENTERED_AT.set(entered_at)
                    try:
                        result = await super().call_tool(name, arguments)
                    finally:
                        read_batch.ENTERED_AT.reset(token)
            sent = self._within_declared_size(name, result)
            if sent is result:
                # The net let the body's answer through: what it cut or refused went out.
                body.keep(sent)
        if fits:
            _log_fits(name, arguments, fits)
        return sent

    def _refuse_unknown_arguments(
        self, name: str, arguments: Any, user_id: int | None
    ) -> CallToolResult | None:
        """The ``unknown_parameter`` refusal for an argument the tool does not take, else ``None``.

        Before #3484 such an argument was dropped by validation without a word, and the
        tool ran as if it had not been sent, answering ``ok: true``: ``secton`` ran
        ``codekeeper_docs_get_section`` as a map, ``outline=true`` sent to
        ``codekeeper_get_file`` read the range or the whole file, and a misspelled
        check (``expected_content_sha256``, ``expected_unicode_escapes``) wrote without
        checking. A refusal and not a warning beside the answer, and on every tool,
        because a write tool that ran and then said "this argument was not read" had
        already written. And a tool answer of our own, not ``extra="forbid"``: a
        validation error leaves as an exception, its message reaches PostHog as
        ``$mcp_error_message``, and it carries the head and the tail of the rejected
        value — a ``content`` under a misspelled name would have shipped a piece of
        the content.

        A key is unknown when it is neither in the tool's ``accepted_keys`` nor in
        ``STALE_SCHEMA_ARGUMENTS`` (``analytics.py``), the names a client holding an
        older tool list still sends. Left alone, each answered as before:

        * **a name that is not registered** — the SDK answers it, and PostHog's virtual
          ``get_more_tools``, whose real argument is ``context``, keeps working;
        * **an admin tool, for a caller who is not the admin** (or for no caller — a
          call outside a request): the body's ``require_admin`` answers ``admin_only``,
          and ``allowed`` would list the parameters of a tool ``tools/list`` hides from
          them;
        * **a tool registered past** :meth:`add_tool`, which carries the SDK's metadata
          and not :class:`_RawStringMetadata`. That is a static state, not a failure:
          such a tool also parses its strings as JSON and runs its body on the loop,
          and ``test_every_registered_tool_carries_the_string_preserving_metadata``
          is what keeps there being none;
        * **arguments that are not an object** — the SDK's validation answers them.
        """
        tool = self._tool_manager.get_tool(name)
        if tool is None or not isinstance(arguments, dict):
            return None
        if name in _ADMIN_TOOLS and not (user_id is not None and is_admin_user(user_id)):
            return None
        metadata = tool.fn_metadata
        if not isinstance(metadata, _RawStringMetadata):
            return None
        unknown = [key for key in arguments
                   if key not in metadata.accepted_keys and key not in STALE_SCHEMA_ARGUMENTS]
        if not unknown:
            return None
        return _refusal_result(_unknown_parameter_refusal(name, unknown, metadata.advertised_names))

    def _within_declared_size(self, name: str, result: Any) -> Any:
        """The last-resort net: a tool never sends more than it declared in ``tools/list``.

        **This is a net, not the fix — and a catch here is a bug in the tool, not
        the system working.** Every tool that declares a ceiling fits its own
        answer, where it knows what to cut and what to say: a line range that
        ends early at a line boundary, ``page_too_large`` with the ``per_page``
        that caused it, ``answer_too_large`` pointing at ``lines``/``outline``/
        ``include_content=false``. A refusal from here knows none of that and
        can only say "ask for less". It exists because the declaration is a
        promise to the client — Claude Code lifts its own limit for the tool on
        the strength of it (``answer_size.DECLARED_SIZE_KEY``) — and a promise
        kept only by each tool remembering to keep it breaks the day one tool
        forgets.

        Every path to a tool body passes here, both branches of
        :meth:`call_tool`, and it runs **above** ``FastMCP.call_tool`` — above the
        PostHog wrapper on ``ToolManager.call_tool`` too — so what is measured is
        exactly what the low-level handler sends (:func:`_sent_bytes`). The
        ceiling is read off the tool's own registration (``Tool.meta``), the same
        ``meta`` that ``tools/list`` sends, and not from a list kept beside it: a
        tool that declares is held to what it declared, and one that does not is
        left alone.

        A refusal is logged as a WARNING that names the tool and the numbers only
        — never the arguments or the answer (K13) — with a fixed marker,
        ``answer_size_net``, to search for. ``$mcp_tool_call`` in PostHog is
        captured **below** this method and records the tool's own answer, so the
        log line is where a catch shows.
        """
        tool = self._tool_manager.get_tool(name)
        declared = (tool.meta or {}).get(answer_size.DECLARED_SIZE_KEY) if tool is not None else None
        if declared is None:
            return result
        sent = _sent_bytes(result)
        if sent is not None and sent <= declared:
            return result
        logger.warning(
            "answer_size_net: %s sent %s bytes over its declared %d; the tool did not fit its own "
            "answer, refused here",
            name, "unmeasurable" if sent is None else sent, declared,
        )
        refusal: dict[str, Any] = {"ok": False, **answer_fit.too_large(sent, budget=declared),
                                   "hint": _NET_HINT}
        return _refusal_result(refusal)

    def set_instructions(self, text: str) -> None:
        """Set the ``instructions`` every ``initialize`` answers with.

        ``FastMCP.instructions`` is a read-only property over the low-level
        server's plain ``instructions`` attribute, which
        ``Server.create_initialization_options`` reads on every call — once per
        request in stateless HTTP (``_handle_stateless_request`` in
        ``mcp/server/streamable_http_manager.py``, ``mcp 1.28.1``). So setting it
        before the app serves anything is the same as passing it to the
        constructor. :func:`build_mcp` needs it later than that because the text
        depends on what ``instrument_mcp_server`` installed.
        """
        self._mcp_server.instructions = text

    def batch_item_cap(self) -> int:
        """How many items one ``codekeeper_read_batch`` call may carry on this server.

        One answer for the refusal here and for the tool body, read off the one
        limiter this server charges — see :func:`read_batch.item_cap`.
        """
        return read_batch.item_cap(self._tool_rate_limiter.per_minute)

    def _caller_identity(self) -> int | None:
        """Whose budget a call is charged to — or ``None`` when there is nobody to charge.

        Outside a request ``Server.request_context`` raises ``LookupError``
        ("If called outside of a request context, this will raise a
        LookupError" — ``mcp/server/lowlevel/server.py``): no client, nothing
        to count, and the tool bodies keep answering as they do in the tests
        that call them directly. Inside a request the identity is
        ``current_user_id`` on the SDK's context — the same function every gate
        uses, in both auth modes. Its documented failure, ``PermissionError``
        (no identity on the request), is unreachable for a ``tools/call`` in
        production, because both auth modes reject an unauthenticated request
        upstream: ``RequireAuthMiddleware`` on the ``/mcp`` mount in OAuth
        mode, ``PATAuthMiddleware`` in PAT mode. So answering ``None`` there is
        not a way past the limiter; the test that reaches it does so by
        monkeypatching ``current_user_id``.
        """
        try:
            self._mcp_server.request_context
        except LookupError:
            return None
        try:
            return current_user_id(self.get_context())
        except PermissionError:
            return None

    async def list_tools(self):  # type: ignore[override]
        tools = await super().list_tools()
        if self._request_is_admin():
            return tools
        return [t for t in tools if t.name not in _ADMIN_TOOLS]

    def _request_is_admin(self) -> bool:
        try:
            return is_admin_user(current_user_id(self.get_context()))
        except Exception:
            return False


def _transport_security() -> TransportSecuritySettings:
    """DNS-rebinding protection config for the Streamable-HTTP transport.

    That protection targets *localhost* servers (a malicious web page tricking a
    browser into calling 127.0.0.1). This server is public and Bearer-token
    gated, so the default host check only blocks legitimate access behind a real
    domain (HTTP 421 "Invalid Host header"). Default: OFF. Set MCP_ALLOWED_HOSTS
    (comma-separated; wildcards like ``*.onrender.com`` allowed) to lock it down.
    """
    hosts = [h.strip() for h in os.getenv("MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    origins = [o.strip() for o in os.getenv("MCP_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    # Gate on hosts only. The host allow-list is what enforces the check; turning
    # protection on with an empty allowed_hosts (e.g. only MCP_ALLOWED_ORIGINS
    # set) would reject every request with HTTP 421. Origins refine an
    # already-locked-down server, so they ride along but never enable it alone.
    if hosts:
        return TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=hosts,
            allowed_origins=origins,
        )
    return TransportSecuritySettings(enable_dns_rebinding_protection=False)


def build_mcp(
    backend: Any,
    *,
    name: str = "CodeKeeper",
    auth_provider: Any = None,
    auth_settings: Any = None,
    repo_backend: Any = None,
    rate_limit_per_minute: int | None = None,
    tool_rate_limiter: ToolRateLimiter | None = None,
    public_url: str | None = None,
    max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
) -> FastMCP:
    """``rate_limit_per_minute`` או ``tool_rate_limiter`` — אחד מהשניים, לא שניהם.

    ``tool_rate_limiter`` הוא הדרך של ``build_app``: הוא בונה מופע אחד ומעביר אותו
    לכאן, לראוט ההעלאה ולראוט ההורדה, כדי שהעלאה, שמירה והורדה יהיו קריאות מאותה מכסה.
    שניהם יחד הם ``TypeError`` ולא העדפה שקטה של אחד — מספר שנשלח ונבלע היה
    נראה כמו מגבלה שחלה. בלי אף אחד — ``DEFAULT_RATE_LIMIT_PER_MINUTE``, כמו עד
    היום. ``public_url`` — ``MCP_SERVER_URL``, ל-host שבפקודות ההעלאה וההורדה בתיאורים.

    ``max_request_bytes`` — התקרה של ``BodySizeLimitMiddleware``, ש-``build_app`` מעביר לכאן
    כדי שגם התקרה של ה-SDK על ``/mcp`` תהיה אותו מספר (הנימוק ליד ``max_request_body_size``
    למטה). ברירת המחדל זהה לזו של ``build_app``.
    """
    if tool_rate_limiter is not None and rate_limit_per_minute is not None:
        raise TypeError("pass rate_limit_per_minute or tool_rate_limiter, not both")
    if tool_rate_limiter is None:
        tool_rate_limiter = ToolRateLimiter(
            DEFAULT_RATE_LIMIT_PER_MINUTE if rate_limit_per_minute is None else rate_limit_per_minute
        )
    kwargs: dict[str, Any] = {
        "stateless_http": True,
        "transport_security": _transport_security(),
        # מ-mcp 1.29.0 ל-SDK יש תקרה משלו על גוף הבקשה ל-``/mcp`` (``RequestBodyLimitMiddleware``,
        # בתוך ``StreamableHTTPSessionManager``), עם ``DEFAULT_MAX_REQUEST_BODY_SIZE`` כברירת מחדל
        # (``mcp/server/transport_security.py``, נקרא ב-mcp 1.30.0). ‏``MCP_MAX_REQUEST_BYTES``
        # ו-``MAX_CODE_SIZE`` מעלים את התקרה שלנו גם מעליה, ובלי הערך הזה בקשה שאנחנו מתירים הייתה
        # נדחית בפנים, ב-413 של טקסט פשוט. מספר אחד לשתי השכבות. כשהן שוות, שלנו עונה ראשונה:
        # היא החיצונית, והתשובה שלה נוקבת בסיבה (``body_too_large``). ``tests/test_mcp_limits.py``
        # מריץ בקשה גדולה מברירת המחדל של ה-SDK, בשני מצבי האימות.
        "max_request_body_size": max_request_bytes,
    }
    if auth_provider is not None and auth_settings is not None:
        # Enables the SDK's OAuth endpoints (.well-known / authorize / token /
        # register) plus the auth layer that calls provider.load_access_token.
        kwargs["auth_server_provider"] = auth_provider
        kwargs["auth"] = auth_settings
    mcp: FastMCP = AdminAwareFastMCP(name, tool_rate_limiter=tool_rate_limiter, **kwargs)
    # נבנים ברישום ולא בייבוא: התקרה היא זו שהשירות רץ איתה, וה-host מהתצורה.
    code_limit = handlers.max_code_size()
    # בסיס אחד לשתי הפקודות: הבדיקה של ``MCP_SERVER_URL`` רצה פעם אחת, וכתובת שנדחתה
    # כותבת WARNING אחד בעלייה ולא אחד לכל ראוט.
    commands_base = public_base_for(public_url)
    upload_url = f"{commands_base}{UPLOAD_PATH}"
    download_url = f"{commands_base}{DOWNLOAD_PATH}"
    # תקרת התיאור — קבוע בקוד ולא תצורה, ובכל זאת נקראת כאן, מהמודול ולא משם
    # שיובא בייבוא: כך התיאורים נבנים מאותו ערך שהאכיפה קוראת באותו רגע.
    description_limit = file_description.FILE_DESCRIPTION_MAX_CHARS
    # PostHog MCP analytics. It leaves the schemas of the registered tools as
    # they are (``context`` is off — why, in the docstring of
    # ``instrument_mcp_server``) and adds one virtual tool, ``get_more_tools``;
    # ``tests/test_mcp_pre_parse_json.py`` runs the tools with it switched on.
    # Must run before ``streamable_http_app()`` below, which the same call also
    # wraps. See ``mcp_server/analytics.py`` for the privacy gate.
    lists_missing_capability_tool = instrument_mcp_server(mcp)

    @mcp.tool(
        name="codekeeper_list_files",
        description=(
            "List the user's saved code files (metadata only, no code)."
            + _DESCRIPTION_AGE_DOC
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def list_files(ctx: Context, page: int = 1, per_page: int = 50) -> dict:
        return handlers.list_files(backend, current_user_id(ctx), page=page, per_page=per_page)

    @mcp.tool(
        name="codekeeper_search_code",
        # התיאור היה משפט אחד שלא אמר דבר על סמנטיקת ההתאמה, ולכן סוכן
        # הניח substring כמו בשני החיפושים האחרים, חיפש ``**`` או שם
        # חלקי, קיבל אפס — והסיק שהמחרוזת אינה קיימת. המנוע כאן הוא
        # ``$text`` של מונגו, והוא מתאים מילים שלמות. נמדד: ``handof``
        # מחזיר אפס בזמן ש-``handoff`` מחזיר שלוש תוצאות.
        description=(
            "Find saved files by whole-word text match (no substrings); returns "
            "metadata only. Matching is by whole words, not substrings: "
            "`handof` does not find `handoff`, and a query of punctuation "
            "alone — `**`, `[`, `()` — matches nothing at all, because "
            "punctuation is not indexed as a word. This is the one search "
            "tool that does NOT do substring matching; for a literal string "
            "inside a mirrored repo use codekeeper_search_repo, and inside "
            "one saved file use the query parameter of codekeeper_get_file."
            + _DESCRIPTION_AGE_DOC
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def search_code(ctx: Context, query: str, language: str | None = None, limit: int = 20) -> dict:
        results = handlers.search_code(
            backend, current_user_id(ctx), query=query, language=language, limit=limit
        )
        return {"query": query, "count": len(results), "results": results}

    @mcp.tool(
        name="codekeeper_get_file",
        description=(
            "Read a saved file whole, or only a line range (lines), the lines "
            "matching a string (query), or one Markdown section (toc, section). "
            "Pick the file by name or id (optional version number). "
            + _RANGE_DOC
            # **הפירוט על ``query`` יושב בתיאור הפרמטר ולא כאן**, מאותה סיבה
            # שהפירוט על ``outline`` ועל ``symbol`` עבר משם: צירופו לכאן הביא
            # את התיאור ל-1,726 תווים, מעל התקרה שהלקוח מגיש. מה שנשאר כאן
            # הוא **ההפניה** — סוכן שלא יֵדע ש-``query`` קיים לא יפתח את סכמת
            # הפרמטרים כדי לגלות אותו, וזה בדיוק הפיצ'ר שאף אחד לא קורא לו.
            # ההפניה נאכפת בטסט, בשני קצותיה. אותה שרשרת גילוי ל-``toc`` ול-``section``.
            #
            # **משפט הפניה אחד ולא שניים, מאז שהמשפט הראשון נוקב בשלושת המצבים.** עד
            # אז שני משפטים כאן הסבירו כל מצב במילים ("Or pass query=... to get only
            # the lines", "For a Markdown file, pass toc=true..."), והמשפט הראשון
            # החדש אומר את אותו הדבר — כלומר עותק שני, שגם הביא את התיאור ל-1,437
            # תווים, מעל התקרה בטסטים. מה שנשאר כאן הוא מה שאין במשפט הראשון:
            # **שהפירוט יושב בפרמטרים**, בשמם.
            + " The query parameter, and the toc and section parameters, say"
            " how each mode works."
            + _GET_FILE_SHA256_DOC
            + _DOWNLOAD_TOOL_DOC
            + _DESCRIPTION_AGE_DOC
        ),
        annotations=_READ_ONLY_TOOL,
        # תקרת התשובה, מוצהרת ב-``tools/list`` ואכופה בכלי עצמו (``answer_size``).
        meta=answer_size.declared_size_meta(),
    )
    @_described_at_registration(file_id=_file_id_param_doc(download_url))
    def get_file(
        ctx: Context,
        file_name: str | None = None,
        file_id: str | None = None,
        version: int | None = None,
        lines: StrictLines | None = None,
        query: Annotated[str | None, Field(description=_QUERY_DOC)] = None,
        context_lines: StrictInt | None = None,
        max_results: int | None = None,
        # ``bool`` רגיל, כמו ``outline`` וכל דגל אחר כאן — לא strict. הנימוק, ומה
        # שנשאר מאחורי הסכימה, מעל ``StrictInt`` ב-``handlers.py`` (#3472, WARN-002).
        toc: Annotated[bool, Field(description=_FILE_TOC_DOC)] = False,
        section: Annotated[str | None, Field(description=_FILE_SECTION_DOC)] = None,
        # ``int`` ולא ``StrictInt``, **בדיוק** כמו ב-``codekeeper_docs_get_section``,
        # שהעימוד שלו הוא העימוד כאן — אותה החלטת עקביות כמו ``max_results`` מול
        # ``codekeeper_search_repo``. ``None`` ולא ברירת המחדל של שם, כי כאן
        # "לא נשלח" נושא משמעות: ``max_chars`` בלי ``section`` נדחה.
        max_chars: int | None = None,
        offset: int | None = None,
        # ``StrictInt`` ולא ``int``, בניגוד ל-``max_chars``: עומק נקרא כמספר שלם ותו לא,
        # ו-``"2"`` או ``true`` שהיו מומרים בשקט הם בדיוק הקריאה השגויה שמעל ``StrictInt``
        # ב-``handlers.py``. ``None`` — "לא נשלח" — כמו ``max_chars``: בלעדיו אין סירוב.
        max_depth: Annotated[StrictInt | None, Field(description=_FILE_MAX_DEPTH_DOC)] = None,
    ) -> dict:
        doc = handlers.get_file(
            backend,
            current_user_id(ctx),
            file_name=file_name,
            file_id=file_id,
            version=version,
            lines=lines,
            query=query,
            context_lines=context_lines,
            max_results=max_results,
            section=section,
            toc=toc,
            max_chars=max_chars,
            offset=offset,
            max_depth=max_depth,
        )
        if doc is None:
            return {"found": False}
        # מעטפת שגיאה של טווח לא חוקי אינה "קובץ" — היא מוחזרת כפי שהיא,
        # באותה צורה שבה ``codekeeper_get_repo_file`` מדווח על אותה שגיאה.
        if doc.get("ok") is False:
            return doc
        # תשובת ``query``, ``toc`` או ``section`` היא כבר מעטפת שלמה — ``found``
        # ו-``file`` בתוכה, ולצידם המופעים או הסעיף. עטיפה נוספת הייתה קוברת
        # אותה תחת ``file``.
        #
        # התנאי הוא **מה שביקשנו** ולא צורת מה שחזר: בדיקה על
        # ``doc["status"]`` הייתה מסתעפת לפי שדה במסמך של המשתמש, ומסמך
        # שנושא במקרה שדה בשם הזה היה משנה את צורת התשובה.
        if query is not None or toc or section is not None:
            return doc
        # קריאה מלאה או טווח: המעטפת ``{"found": true, "file": ...}`` נבנית שם, יחד
        # עם תקציב הבתים — טווח שנגמר מוקדם על גבול שורה, או ``answer_too_large``. גם
        # כאן לפי **מה שביקשנו** (``lines``), מאותו נימוק: מסמך עם שדה ``range`` משלו
        # היה הופך קריאה מלאה לטווח, או קורס (ריוויו Han על #3492, WARN-002).
        return file_read_answer({"found": True, "file": doc}, ranged=lines is not None)

    @mcp.tool(
        name="codekeeper_save_file",
        description=(
            "Create a NEW file. Refuses with file_exists when file_name is already "
            "taken: saving over it would bury the old content, which the search and "
            "the file page both show by latest version only. Change an existing file "
            "with codekeeper_edit_file / codekeeper_append_file — those keep the old "
            "versions. The description set here applies to a new file only; to "
            "refresh a stale description on a file that already exists, use "
            "codekeeper_update_file_description, which changes nothing else. "
            "Requires write permission."
            + _UPLOAD_ID_TOOL_DOC
            + _WRITE_SHA256_DOC
        ),
        annotations=_WRITE_TOOL,
    )
    @_described_at_registration(
        code=_code_param_doc(code_limit),
        description=_save_description_param_doc(description_limit),
        upload_id=_upload_id_param_doc("code", upload_url, _UPLOAD_HASH_AFTER_SAVE),
    )
    def save_file(
        ctx: Context,
        file_name: str,
        # ``str = ""`` ולא ``str | None``: לתוכן ריק כבר יש סירוב (``empty_code``),
        # ולכן "לא נשלח" ו"נשלח ריק" מקבלים אותה תשובה והחוזה לא משתנה. ובלי
        # ``null`` בסכימה, לקוח אינו ממיר את המילה ``null`` בתוכן ל-``null``.
        code: str = "",
        language: str | None = None,
        description: str = "",
        upload_id: str | None = None,
        # ``StrictInt | None`` — הנימוק בפרמטר של ``codekeeper_edit_file``.
        expected_unicode_escapes: Annotated[
            StrictInt | None, Field(description=_SAVE_ESCAPES_DOC)
        ] = None,
    ) -> dict:
        require_write(ctx)  # reject a read-only token before touching anything
        return handlers.save_file(
            backend,
            current_user_id(ctx),
            file_name=file_name,
            code=code,
            language=language,
            description=description,
            upload_id=upload_id,
            expected_unicode_escapes=expected_unicode_escapes,
        )

    @mcp.tool(
        name="codekeeper_edit_file",
        description=(
            "Edit an existing file by exact find-and-replace (old_string -> new_string) "
            "without resending the whole file; saved as a new non-destructive version. "
            "old_string must match exactly, whitespace included; if it occurs more than "
            "once, pass a longer unique snippet or set replace_all=true. For several "
            "places in one file, codekeeper_multi_edit_file saves them as one version."
            # **שני משפטים, לפי הטקסט** — ההערה מעל ``_OTHER_BACKSLASHES_DOC``.
            # ``old_string`` ו-``new_string`` מוצהרים ``str`` בדיוק, ברמה העליונה, ולכן
            # ``pre_parse_json`` של ה-SDK מדלג עליהם בעצמו (``field_info.annotation is not
            # str``, mcp 1.28.1) — מה שהגיע לשרת הוא מה שהכלי מקבל, ולכן לוכסן שאינו
            # escape של יוניקוד בטוח כאן. מה שקרה לפני שהבקשה יצאה אינו בידי השרת:
            # "as they were sent", לא "as you wrote them" — ו-escape של יוניקוד הוא
            # בדיוק המקרה שבו השניים נפרדים. הענפים בתיאור ``new_string``, והשער שמסרב
            # לפני הכתיבה נקוב כאן בשמו: המשפט בתיאור הכלי הוא הגילוי.
            f" old_string and new_string reach this tool as they were sent, so "
            f"{_OTHER_BACKSLASHES_DOC} are safe here. "
            f"{_UNICODE_ESCAPE_AS_TEXT_DOC[0].upper()}{_UNICODE_ESCAPE_AS_TEXT_DOC[1:]} is "
            f"not: it {_UNICODE_ESCAPE_HAZARD_DOC} — pass expected_unicode_escapes to "
            "refuse such a write; see new_string."
            + _EXPECTED_SHA256_TOOL_DOC
            + " Requires write permission."
            + _WRITE_SHA256_DOC
        ),
        annotations=_WRITE_TOOL,
    )
    def edit_file(
        ctx: Context,
        file_name: str,
        old_string: str,
        # ``str`` בדיוק, עם תיאור: ``_keeps_raw_string`` קולף את ה-``Annotated``, וה-SDK
        # קורא את ``FieldInfo.annotation``, שהוא ``str`` — המחרוזת מגיעה כמו שנשלחה.
        new_string: Annotated[str, Field(description=_NEW_STRING_PARAM_DOC)],
        replace_all: bool = False,
        expected_content_sha256: Annotated[
            str | None, Field(description=_EXPECTED_SHA256_PARAM_DOC)
        ] = None,
        # ``StrictInt`` ולא ``int``: נמדד (``pydantic 2.12.3`` דרך ``mcp 1.28.1``) ש-``int``
        # רגיל ממיר ``true`` ל-1 ו-``"2"`` ל-2 — ו-``true`` שנקרא "escape אחד" הוא בדיוק
        # הקריאה השגויה שמעל ``StrictInt`` ב-``handlers.py``. ``None`` — "לא נשלח" — ולא
        # ``0``: אפס הוא הצהרה, ובלי הפרמטר אין בדיקה. מספר שלילי עובר את ה-SDK ונענה
        # בגוף, ``invalid_expected_unicode_escapes``.
        expected_unicode_escapes: Annotated[
            StrictInt | None, Field(description=_EXPECTED_UNICODE_ESCAPES_PARAM_DOC)
        ] = None,
    ) -> dict:
        require_write(ctx)  # reject a read-only token before touching anything
        return handlers.edit_file(
            backend,
            current_user_id(ctx),
            file_name=file_name,
            old_string=old_string,
            new_string=new_string,
            replace_all=replace_all,
            expected_content_sha256=expected_content_sha256,
            expected_unicode_escapes=expected_unicode_escapes,
        )

    @mcp.tool(
        name="codekeeper_multi_edit_file",
        description=_MULTI_EDIT_DESCRIPTION,
        # כלי כתיבה: ``_WRITE_TOOL`` הוא מה ש-``_declares_write`` קורא, ולכן הגוף רץ
        # בתור הכתיבה של העובד היחיד — וזה גם מה שהופך את ``expected_content_sha256``
        # לאטומי מול כותבי MCP אחרים.
        annotations=_WRITE_TOOL,
    )
    @_described_at_registration(edits_upload_id=_edits_upload_id_param_doc(upload_url))
    def multi_edit_file(
        ctx: Context,
        file_name: str,
        edits: Annotated[
            list[Any],
            Field(
                # **רשות, עם רשימה ריקה כברירת מחדל — ולא ``list[Any] | None``**, מאותו
                # נימוק של ``code`` ב-``save_file``: לרשימה ריקה כבר יש סירוב
                # (``missing_edits``), ולכן "לא נשלח" ו"נשלח ריק" מקבלים אותה תשובה,
                # הסכימה אינה מתירה ``null``, וה-``TypeError`` של הגוף על מה שאינו
                # רשימה נשאר נכון. ``default_factory`` ולא ``= []`` בחתימה: רשימה אחת
                # שמשותפת לכל הקריאות היא ברירת מחדל ניתנת-לשינוי (B006). נמדד על
                # mcp 1.28.1: הפרמטר יוצא מ-``required``, ``null`` נדחה בוולידציה,
                # ורשימה שנשלחה כמחרוזת JSON עדיין מפוענחת.
                default_factory=list,
                description=_EDITS_PARAM_DOC,
                # **``list[Any]`` ולא ``list[EditPair]``, כמו ``items`` של
                # ``codekeeper_read_batch``.** ה-SDK מאמת את כל הארגומנטים לפני שהגוף
                # רץ, ומכשיל את הקריאה ב-``ToolError`` שנושא את ``str()`` של שגיאת
                # pydantic — כולל ``input_value``, כלומר תוכן הזוג, אל
                # ``$mcp_error_message`` — בלי ``index``. כאן ה-SDK בודק רק שזו רשימה,
                # והגוף מאמת כל זוג ב-``handlers.EditPair`` ועונה ``invalid_edit``.
                # הסכימה שהלקוח רואה נגזרת מאותו מודל. ובלי ``str`` ב-annotation,
                # ``_RawStringMetadata`` משאיר את המפתח לפענוח של ה-SDK, ורשימה שנשלחה
                # כמחרוזת JSON (Claude Desktop) עדיין נהיית רשימה.
                json_schema_extra={"items": handlers.EDIT_PAIR_JSON_SCHEMA},
            ),
        ],
        expected_content_sha256: Annotated[
            str | None, Field(description=_EXPECTED_SHA256_PARAM_DOC)
        ] = None,
        # ``edits_upload_id`` ולא ``upload_id``: ב-``save_file`` וב-``append_file``
        # ``upload_id`` הוא תוכן הקובץ, וכאן ההעלאה היא רשימת הזוגות. אותו שם לשתי
        # משמעויות היה מלכודת לסוכן. התיאור נבנה ברישום (הדקורטור שמעל).
        edits_upload_id: str | None = None,
    ) -> dict:
        # ``def`` ולא ``async def``, בכוונה: כלי כתיבה אסינכרוני נופל ברישום
        # (``_offload_to_thread``), כי הוא היה עוקף את תור הכתיבה.
        require_write(ctx)  # reject a read-only token before touching anything
        return handlers.multi_edit_file(
            backend,
            current_user_id(ctx),
            file_name=file_name,
            edits=edits,
            expected_content_sha256=expected_content_sha256,
            edits_upload_id=edits_upload_id,
        )

    @mcp.tool(
        name="codekeeper_append_file",
        description=(
            "Append text to the end of an existing file without resending it (a newline "
            "separator is inserted first when the file doesn't end with one); saved as "
            "a new non-destructive version."
            + _EXPECTED_SHA256_TOOL_DOC
            + " Requires write permission."
            + _UPLOAD_ID_TOOL_DOC
            + _WRITE_SHA256_DOC
        ),
        annotations=_WRITE_TOOL,
    )
    @_described_at_registration(
        content=_content_param_doc(code_limit),
        upload_id=_upload_id_param_doc("content", upload_url, _UPLOAD_HASH_AFTER_APPEND),
    )
    def append_file(
        ctx: Context,
        file_name: str,
        # ``str = ""`` ולא ``str | None`` — מאותו נימוק של ``code`` ב-``save_file``.
        content: str = "",
        expected_content_sha256: Annotated[
            str | None, Field(description=_EXPECTED_SHA256_PARAM_DOC)
        ] = None,
        upload_id: str | None = None,
        # ``StrictInt | None`` — הנימוק בפרמטר של ``codekeeper_edit_file``.
        expected_unicode_escapes: Annotated[
            StrictInt | None, Field(description=_APPEND_ESCAPES_DOC)
        ] = None,
    ) -> dict:
        require_write(ctx)  # reject a read-only token before touching anything
        return handlers.append_file(
            backend,
            current_user_id(ctx),
            file_name=file_name,
            content=content,
            expected_content_sha256=expected_content_sha256,
            upload_id=upload_id,
            expected_unicode_escapes=expected_unicode_escapes,
        )

    @mcp.tool(
        name="codekeeper_update_file_description",
        # **התיאור קצר בכוונה, והקיצור עצמו הוא החלטה.** גרסה קודמת שלו
        # עמדה על כמעט 1,000 תווים ונשאה שישה דברים שסוכן אינו צריך: מה
        # הוובאפ מציע (הוא לא שם), ש-``codekeeper_list_versions`` לא יראה
        # את השינוי (נגזר מ"לא נוצרת גרסה"), מה תחזיר קריאה של גרסה ישנה
        # (פירוט יתר של המשפט על הגרסה האחרונה), שתגיות אינן נוגעות (שם
        # הכלי אומר ``description``), ושאין התראה (לא קיים בעולם של הסוכן).
        #
        # מה שנשאר הוא מה שמשנה **בזמן הבחירה**: מה הכלי עושה, מתי לבחור
        # בו על פני האחרים, ומה בלתי הפיך. הפירוט המלא חי ב-
        # ``docs/mcp-server-state.rst`` (``mcp-update-description``) — שם יש מקום,
        # וכאן כל משפט מתחרה על תשומת הלב של הסוכן.
        #
        # **והתקרה חזרה לכאן, בכוונה (#3489).** בקיצור הקודם גם המשפט על תיאור
        # ארוך יצא, כרעש עד שהשגיאה מגיעה — וסוכנים דיווחו שגילו את התקרה רק
        # מקריאה שנכשלה, ושהסירוב לא אמר אם היא בתווים או בבתים. המספר עצמו
        # בתיאור הפרמטר ``description`` (``_update_description_param_doc``, נבנה
        # מהקבוע ברישום); כאן רק שמות שדות הסירוב, כדי שסוכן יידע מה לקרוא בו.
        # כדי להישאר בתקרה המקומית של הכלי (``tests/test_mcp_update_file_description.py``)
        # המשפט נכנס במקום מילים, לא לצידן — אף עובדה לא יצאה.
        #
        # **"existing" נשאר, ובכוונה.** הכלי אינו יוצר קובץ, ו-"Replace a file's
        # description" אינו אומר את זה; בקיצור הראשון המילה יצאה, וחזרה על חשבון
        # "without changing its content" ← "not its content" (אותה עובדה). טסט מקבע.
        # עובדה חדשה על **ערך** הפרמטר שייכת ל-``_update_description_param_doc`` ולא
        # לכאן — אבל אחרי המשפט הראשון שלו היא לא תגיע ללקוח שמקצר תיאורי פרמטרים
        # לכ-120 תווים (האזהרה ליד ``_TOOL_DESCRIPTION_MAX_CHARS``), ולכן מה שכל סוכן
        # חייב לראות נשאר כאן, במקום משפט אחר.
        description=(
            "Replace an existing file's description, not its content. Use it "
            "when the stored one no longer matches the file: codekeeper_save_file "
            "sets one only on a new file, and edits keep the old one. No new "
            "version is created, so the previous description is not kept in "
            "history; the reply returns it. Only the latest version "
            "is updated. An empty description clears it. It marks the description "
            "as checked, resetting description_age_versions to 0, so resending the "
            "same text says it still fits. Too long: description_too_long, with "
            "max_chars and actual_chars. Requires write permission."
        ),
        annotations=_UPDATE_IN_PLACE_TOOL,
    )
    @_described_at_registration(
        description=_update_description_param_doc(description_limit),
    )
    def update_file_description(ctx: Context, file_name: str, description: str) -> dict:
        require_write(ctx)  # reject a read-only token before touching anything
        return handlers.update_file_description(
            backend,
            current_user_id(ctx),
            file_name=file_name,
            description=description,
        )

    @mcp.tool(
        name="codekeeper_list_versions",
        # נבנה ברישום, כי פקודת ההורדה נושאת את ה-host מהתצורה — ראו ``_list_versions_doc``.
        description=_list_versions_doc(download_url),
        annotations=_READ_ONLY_TOOL,
    )
    def list_versions(ctx: Context, file_name: str) -> dict:
        versions = handlers.list_versions(backend, current_user_id(ctx), file_name=file_name)
        return {"file_name": file_name, "count": len(versions), "versions": versions}

    @mcp.tool(
        name="codekeeper_list_collections",
        description="List the user's collections (named folders of files).",
        annotations=_READ_ONLY_TOOL,
    )
    def list_collections(ctx: Context, limit: int = 100) -> dict:
        return handlers.list_collections(backend, current_user_id(ctx), limit=limit)

    @mcp.tool(
        name="codekeeper_get_collection",
        description="Get a single collection by its id.",
        annotations=_READ_ONLY_TOOL,
    )
    def get_collection(ctx: Context, collection_id: str) -> dict:
        return handlers.get_collection(backend, current_user_id(ctx), collection_id=collection_id)

    @mcp.tool(
        name="codekeeper_get_collection_items",
        description="List files in a collection (paginated); optional folder filter.",
        annotations=_READ_ONLY_TOOL,
    )
    def get_collection_items(
        ctx: Context,
        collection_id: str,
        page: int = 1,
        per_page: int = 50,
        folder: str | None = None,
    ) -> dict:
        return handlers.get_collection_items(
            backend,
            current_user_id(ctx),
            collection_id=collection_id,
            page=page,
            per_page=per_page,
            folder=folder,
        )

    @mcp.tool(
        name="codekeeper_list_notes",
        description=(
            "List the user's sticky notes attached to a file (by file_name): content, "
            "the colour (color_id, or color as hex outside the palette), anchored line "
            "(line_start, null when the note floats), timestamps. Same notes shown in the web UI. "
            "include_content=false lists them without their bodies (with the size of "
            "each), and codekeeper_get_note reads one note by its id. A full listing "
            "too big for one reply is refused (answer_too_large) with that hint."
        ),
        annotations=_READ_ONLY_TOOL,
        # תקרת התשובה, מוצהרת ב-``tools/list`` ואכופה בכלי עצמו (``answer_size``).
        meta=answer_size.declared_size_meta(),
    )
    def list_notes(
        ctx: Context,
        file_name: str,
        include_content: Annotated[bool, Field(description=_INCLUDE_CONTENT_PARAM_DOC)] = True,
    ) -> dict:
        return handlers.list_notes(
            backend, current_user_id(ctx), file_name=file_name, include_content=include_content
        )

    @mcp.tool(
        name="codekeeper_create_note",
        description=(
            "Attach a sticky note to an existing saved file. Optional line anchors it to "
            "a 1-indexed source line (as read via codekeeper_get_file); without line the "
            "note floats at a default position. Notes appear in the CodeKeeper web UI. "
            "Requires write permission."
            + _NOTE_WRITE_SHA256_DOC
        ),
        annotations=_WRITE_TOOL,
    )
    def create_note(
        ctx: Context,
        file_name: str,
        content: str,
        line: int | None = None,
        color: Annotated[str | None, Field(description=_NOTE_COLOR_PARAM_DOC)] = None,
        anchor_text: str | None = None,
        # ``StrictInt | None`` — הנימוק בפרמטר של ``codekeeper_edit_file``.
        expected_unicode_escapes: Annotated[
            StrictInt | None, Field(description=_CREATE_NOTE_ESCAPES_DOC)
        ] = None,
        # ``bool | None`` בלי strict, כמו ``is_minimized``: ``None`` הוא "לא נשלח", ו-``false`` נדחה ב-handler.
        decided_without_you: Annotated[bool | None, Field(description=_DECIDED_WITHOUT_YOU_PARAM_DOC)] = None,
    ) -> dict:
        require_write(ctx)  # דחיית טוקן קריאה-בלבד לפני כל נגיעה בנתונים
        return handlers.create_note(
            backend,
            current_user_id(ctx),
            file_name=file_name,
            content=content,
            line=line,
            color=color,
            anchor_text=anchor_text,
            expected_unicode_escapes=expected_unicode_escapes,
            decided_without_you=decided_without_you,
        )

    @mcp.tool(
        name="codekeeper_list_boards",
        description=(
            "List the user's note boards — surfaces that hold sticky notes belonging to "
            "no file (a to-do list, ideas, anything without a natural home in a file). "
            "Returns id, name, whether it is the default board, and a note count. "
            "Creates the default board on first call."
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def list_boards(ctx: Context) -> dict:
        return handlers.list_boards(backend, current_user_id(ctx))

    @mcp.tool(
        name="codekeeper_list_board_notes",
        description=(
            "List the sticky notes on one board (by board_id from codekeeper_list_boards). "
            "Same notes shown on the board page in the web UI. Use codekeeper_list_notes "
            "instead for notes attached to a file. On a large board a full listing is "
            "refused (answer_too_large): pass include_content=false to list the notes "
            "without their bodies (" + _LEAN_NOTE_FIELDS_DOC + "), then read the "
            "ones you need with codekeeper_get_note by id."
        ),
        annotations=_READ_ONLY_TOOL,
        # תקרת התשובה, מוצהרת ב-``tools/list`` ואכופה בכלי עצמו (``answer_size``).
        meta=answer_size.declared_size_meta(),
    )
    def list_board_notes(
        ctx: Context,
        board_id: str,
        include_content: Annotated[bool, Field(description=_INCLUDE_CONTENT_PARAM_DOC)] = True,
    ) -> dict:
        return handlers.list_board_notes(
            backend, current_user_id(ctx), board_id=board_id, include_content=include_content
        )

    @mcp.tool(
        name="codekeeper_create_board_note",
        description=(
            "Add a sticky note to a board (board_id from codekeeper_list_boards). Unlike "
            "codekeeper_create_note this needs no file. mode is 'surface' (sits on the "
            "board, default) or 'screen' (floats against the viewport). An optional title "
            "labels the note and must be unique on that board. Requires write permission."
            + _NOTE_WRITE_SHA256_DOC
        ),
        annotations=_WRITE_TOOL,
    )
    def create_board_note(
        ctx: Context,
        board_id: str,
        content: str,
        color: Annotated[str | None, Field(description=_NOTE_COLOR_PARAM_DOC)] = None,
        mode: str | None = None,
        title: str | None = None,
        # ``StrictInt | None`` — הנימוק בפרמטר של ``codekeeper_edit_file``.
        expected_unicode_escapes: Annotated[
            StrictInt | None, Field(description=_CREATE_BOARD_NOTE_ESCAPES_DOC)
        ] = None,
        decided_without_you: Annotated[bool | None, Field(description=_DECIDED_WITHOUT_YOU_PARAM_DOC)] = None,
    ) -> dict:
        require_write(ctx)  # דחיית טוקן קריאה-בלבד לפני כל נגיעה בנתונים
        return handlers.create_board_note(
            backend,
            current_user_id(ctx),
            board_id=board_id,
            content=content,
            color=color,
            mode=mode,
            title=title,
            expected_unicode_escapes=expected_unicode_escapes,
            decided_without_you=decided_without_you,
        )

    @mcp.tool(
        name="codekeeper_update_note",
        description=(
            "Update an existing sticky note by note_id (from codekeeper_list_notes or "
            "codekeeper_get_note): any "
            "of content, title (rename; empty removes it), line, color, anchor_text, "
            "is_minimized, decided_without_you. Overwrites in place; "
            "when the content changes, the previous body is kept as a version (up to a "
            "fixed number of recent revisions), readable with "
            "codekeeper_list_note_versions. Requires write permission."
            + _NOTE_WRITE_SHA256_DOC
        ),
        # לא ``_UPDATE_IN_PLACE_TOOL``: הדלקה חוזרת של החותמת אינה אידמפוטנטית (ההערה מעל ``_REPLACE_IN_PLACE_TOOL``).
        annotations=_REPLACE_IN_PLACE_TOOL,
    )
    def update_note(
        ctx: Context,
        note_id: str,
        content: str | None = None,
        title: Annotated[str | None, Field(description=_UPDATE_NOTE_TITLE_PARAM_DOC)] = None,
        line: int | None = None,
        color: Annotated[str | None, Field(description=_NOTE_COLOR_PARAM_DOC)] = None,
        anchor_text: str | None = None,
        is_minimized: bool | None = None,
        # ``StrictInt | None`` — הנימוק בפרמטר של ``codekeeper_edit_file``.
        expected_unicode_escapes: Annotated[
            StrictInt | None, Field(description=_UPDATE_NOTE_ESCAPES_DOC)
        ] = None,
        decided_without_you: Annotated[bool | None, Field(description=_DECIDED_WITHOUT_YOU_PARAM_DOC)] = None,
    ) -> dict:
        require_write(ctx)  # דחיית טוקן קריאה-בלבד לפני כל נגיעה בנתונים
        return handlers.update_note(
            backend,
            current_user_id(ctx),
            note_id=note_id,
            content=content,
            title=title,
            line=line,
            color=color,
            anchor_text=anchor_text,
            is_minimized=is_minimized,
            expected_unicode_escapes=expected_unicode_escapes,
            decided_without_you=decided_without_you,
        )

    # -- פתקי ריפו + חיפוש -------------------------------------------------
    #
    # שני כלי פתקי הריפו הם **אדמין בלבד**, כמו ארבעת כלי דפדפן הריפו — אבל
    # נרשמים כאן ולא ב-``_register_repo_tools``, כי הם אינם נוגעים במראה
    # אלא ב-``sticky_notes``. פריסה בלי ``repo_backend`` עדיין מחזיקה אותם.
    @mcp.tool(
        name="codekeeper_list_repo_notes",
        description=(
            "[Admin] List the sticky notes on one file inside a mirrored repository "
            "(repo_name + repo_path, the path as it appears in the repo tree). The same "
            "notes shown in the repo browser in the web UI. The target carries no branch: "
            "a note written on main also shows on a PR branch. Returns orphaned=true when "
            "the path is no longer in the mirrored tree — the notes are still returned."
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def list_repo_notes(ctx: Context, repo_name: str, repo_path: str) -> dict:
        # ערך ההחזרה של ``require_admin`` **הוא** המזהה המאומת. שימוש בו —
        # במקום קריאה שנייה ל-``current_user_id`` — מונע מצב שבו הזהות
        # ששימשה לשער נבדלת מזו ששימשה לשאילתה.
        user_id = require_admin(ctx)
        return handlers.list_repo_notes(
            backend, user_id, repo_name=repo_name, repo_path=repo_path
        )

    @mcp.tool(
        name="codekeeper_list_repo_note_paths",
        description=(
            "[Admin] Map which files inside a mirrored repository carry sticky notes: "
            "returns the repo_path of each, with how many notes sit on it. Start here — "
            "codekeeper_list_repo_notes needs the exact path up front, so without this "
            "map a note can only be found by whoever wrote it. Feed a returned repo_path "
            "straight into codekeeper_list_repo_notes to read the notes themselves."
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def list_repo_note_paths(ctx: Context, repo_name: str) -> dict:
        # ערך ההחזרה של ``require_admin`` **הוא** המזהה המאומת — כמו
        # ב-``list_repo_notes``, ומאותה סיבה.
        user_id = require_admin(ctx)
        return handlers.list_repo_note_paths(backend, user_id, repo_name=repo_name)

    @mcp.tool(
        name="codekeeper_create_repo_note",
        description=(
            "[Admin] Attach a sticky note to a file inside a mirrored repository "
            "(repo_name + repo_path). The note is a remark ABOUT the file — it is stored "
            "in CodeKeeper and never touches the mirror or the GitHub repo. mode is "
            "'surface' (default) or 'screen'. An optional title labels the note and must "
            "be unique on that file. Requires write permission."
            + _NOTE_WRITE_SHA256_DOC
        ),
        annotations=_WRITE_TOOL,
    )
    def create_repo_note(
        ctx: Context,
        repo_name: str,
        repo_path: str,
        content: str,
        color: Annotated[str | None, Field(description=_NOTE_COLOR_PARAM_DOC)] = None,
        mode: str | None = None,
        title: str | None = None,
        # ``StrictInt | None`` — הנימוק בפרמטר של ``codekeeper_edit_file``.
        expected_unicode_escapes: Annotated[
            StrictInt | None, Field(description=_CREATE_REPO_NOTE_ESCAPES_DOC)
        ] = None,
        decided_without_you: Annotated[bool | None, Field(description=_DECIDED_WITHOUT_YOU_PARAM_DOC)] = None,
    ) -> dict:
        # **אדמין לפני כתיבה, ולא ההפך.** בסדר ההפוך משתמש רגיל היה מקבל
        # "צריך טוקן כתיבה" — רמז שטוקן אחר יפתח לו את הכלי, וזה שקר.
        user_id = require_admin(ctx)
        require_write(ctx)
        return handlers.create_repo_note(
            backend,
            user_id,
            repo_name=repo_name,
            repo_path=repo_path,
            content=content,
            color=color,
            mode=mode,
            title=title,
            expected_unicode_escapes=expected_unicode_escapes,
            decided_without_you=decided_without_you,
        )

    @mcp.tool(
        name="codekeeper_add_to_collection",
        description=(
            "Add an existing saved file to an existing collection (collection_id from "
            "codekeeper_list_collections). Use after codekeeper_save_file: saving does not "
            "place a file in a collection. Optional folder and note label it inside the "
            "collection. Fails loudly if the collection or the file does not exist. "
            "Requires write permission."
        ),
        annotations=_WRITE_TOOL,
    )
    def add_to_collection(
        ctx: Context,
        collection_id: str,
        file_name: str,
        folder: str | None = None,
        note: str | None = None,
    ) -> dict:
        require_write(ctx)  # דחיית טוקן קריאה-בלבד לפני כל נגיעה בנתונים
        return handlers.add_to_collection(
            backend,
            current_user_id(ctx),
            collection_id=collection_id,
            file_name=file_name,
            folder=folder,
            note=note,
        )

    @mcp.tool(
        name="codekeeper_note_str_replace",
        description=(
            "Exact find-and-replace inside ONE sticky note (note_id from "
            "codekeeper_get_note, codekeeper_list_notes or codekeeper_search_notes) — send "
            "only the changed snippet, never the whole note. Same semantics as "
            "codekeeper_edit_file: an old_string matching more than once is refused "
            "unless replace_all=true. The write is guarded: if the note changed since "
            "it was read, the answer is conflict — read it again with codekeeper_get_note, "
            "take old_string from that body, and call this tool again. The previous body "
            "is kept as a version, readable with codekeeper_list_note_versions. NOT "
            "idempotent — do not blindly retry: a repeated call re-applies the "
            "replacement to the already-edited body. Requires write permission."
            + _NOTE_WRITE_SHA256_DOC
        ),
        annotations=_REPLACE_IN_PLACE_TOOL,
    )
    def note_str_replace(
        ctx: Context,
        note_id: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
        # ``StrictInt | None`` — הנימוק בפרמטר של ``codekeeper_edit_file``.
        expected_unicode_escapes: Annotated[
            StrictInt | None, Field(description=_NOTE_STR_REPLACE_ESCAPES_DOC)
        ] = None,
        decided_without_you: Annotated[bool | None, Field(description=_DECIDED_WITHOUT_YOU_PARAM_DOC)] = None,
    ) -> dict:
        require_write(ctx)  # דחיית טוקן קריאה-בלבד לפני כל נגיעה בנתונים
        return handlers.note_str_replace(
            backend,
            current_user_id(ctx),
            note_id=note_id,
            old_string=old_string,
            new_string=new_string,
            replace_all=replace_all,
            expected_unicode_escapes=expected_unicode_escapes,
            decided_without_you=decided_without_you,
        )

    @mcp.tool(
        name="codekeeper_list_note_versions",
        description=(
            "Previous revisions of one sticky note (metadata only: version number, when "
            "it was saved, its length in characters — not bytes), newest first. A "
            "revision is kept every time "
            "the note's content is overwritten, up to a fixed number of the most recent "
            "ones. Read one with codekeeper_get_note_version; the current body is "
            "codekeeper_get_note."
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def list_note_versions(ctx: Context, note_id: str) -> dict:
        return handlers.list_note_versions(backend, current_user_id(ctx), note_id=note_id)

    @mcp.tool(
        name="codekeeper_get_note_version",
        description=(
            "Read the content of one PREVIOUS revision of a sticky note (version number "
            "from codekeeper_list_note_versions). The current body is codekeeper_get_note, "
            "which also says which number that body carries — the number this tool will "
            "read it by once it is overwritten through this server (a web-app edit is "
            "not kept in history). To restore a revision, pass its content back to "
            "codekeeper_update_note."
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def get_note_version(ctx: Context, note_id: str, version: int) -> dict:
        return handlers.get_note_version(
            backend, current_user_id(ctx), note_id=note_id, version=version
        )

    # קריאה טהורה — ``readOnlyHint`` אמיתי, לא כמו ``list_boards`` שמוצהר
    # קריאה ובכל זאת יוצר לוח ברירת מחדל (שם זו הכרעה מנומקת, לא תקדים).
    # **אינו** כלי אדמין ואינו ב-``_ADMIN_TOOLS``: פתק ריפו חסום לאדמין בתוך
    # הגוף, ומי שאינו אדמין מקבל עליו ``not_found`` — לא סירוב שמגלה שהמזהה
    # קיים, ולכן גם לא ``require_admin`` שזורק.
    @mcp.tool(
        name="codekeeper_get_note",
        description=(
            "Read ONE sticky note by note_id — the id every note carries in "
            "codekeeper_list_notes, codekeeper_list_board_notes and codekeeper_search_notes. "
            "Use it instead of listing a whole board or file, which can exceed what a client "
            "shows; one note is bounded. The reply carries the note (content, title, its colour "
            "once — color_id, or color as hex — timestamps); version — the number of the CURRENT body (null for an "
            "empty body), which codekeeper_get_note_version reads back by that number once "
            "the body has been overwritten through this server (a web-app edit is not kept in "
            "history); and where the note sits, in exactly the arguments the matching list "
            "tool takes: target with file_name, board_id, or repo_name + repo_path (a repo "
            "note also says orphaned=true when its path is no longer in the mirrored tree). "
            "content is the stored text, byte for byte: copy an old_string for "
            "codekeeper_note_str_replace from it, and repeat this read when that tool answers "
            "conflict. A note you do not own answers not_found, and so does a note on a "
            "mirrored repository unless you are the admin; a note being edited right now "
            "answers conflict — read it again."
            + _GET_NOTE_SHA256_DOC
            + " After the note come its comment threads (threads; see part) — answer them "
            "with codekeeper_comment_note."
        ),
        annotations=_READ_ONLY_TOOL,
        # עם השרשורים התשובה כבר אינה חסומה מראש בגוף הפתק, ולכן הכלי מצהיר על תקרת
        # התשובה ועומד בה בעצמו (``handlers._with_threads``).
        meta=answer_size.declared_size_meta(),
    )
    def get_note(
        ctx: Context,
        note_id: str,
        part: Annotated[str, Field(description=_NOTE_PART_PARAM_DOC)] = "all",
        thread_id: Annotated[str | None, Field(description=_GET_NOTE_THREAD_ID_PARAM_DOC)] = None,
    ) -> dict:
        # זהות אחת לשער ולשאילתה: ``is_admin`` נגזר מאותו ``user_id`` שנשלח
        # ל-handler, ולא מקריאה שנייה ל-``current_user_id`` — אותה הכרעה
        # שמאחורי השימוש בערך ההחזרה של ``require_admin`` ב-``list_repo_notes``.
        user_id = current_user_id(ctx)
        return handlers.get_note(
            backend, user_id, note_id=note_id, is_admin=is_admin_user(user_id),
            part=part, thread_id=thread_id,
        )

    # **MCP App: הפתק מוצג בתוך השיחה** (``mcp_server/note_view.py``). הדף נבנה כאן, ברישום ולא
    # בייבוא, והכתובת שלו נושאת את הגרסה שלו — ה-docstring של המודול מסביר את שניהם. השער
    # הוא של ``codekeeper_get_note`` ומאותו קוד (``handlers._readable_note``), ולכן גם הכלי
    # הזה אינו ב-``_ADMIN_TOOLS``.
    note_page = note_view.build_note_view()
    note_view.register_note_view(mcp, note_page)

    @mcp.tool(
        name="codekeeper_show_note",
        description=(
            "Show ONE sticky note to the user inside the conversation — its title, color and "
            "body, in a view that hosts supporting MCP Apps render next to your reply. Use it "
            "when the user asks to see or open a note, or to show a note after you changed it. "
            "To read a note for yourself, to edit it, or to see its comment threads, use "
            "codekeeper_get_note: this tool returns the same note (content, title, color as hex, "
            "where it sits) without threads or version, so a client that shows no view still gets the "
            "full text. A note you do not own answers not_found, and so does a note on a "
            "mirrored repository unless you are the admin. When you explain a specific part of a "
            "note, show it again with section= or query=: the earlier view has scrolled away, and "
            "the new one opens at that part, marked. Several parts at once: marks=, in one view. "
            "layout_debug=true only when the user asks to see layout measurements."
        ),
        annotations=_READ_ONLY_TOOL,
        # שני ה-``meta`` יחד: הקישור לתצוגה, ותקרת התשובה — אותה הצהרה של ``codekeeper_get_note``,
        # כי גוף הפתק המלא יוצא כאן כטקסט, ובלעדיה Claude Code שומר פתק ארוך לקובץ במקום להקשר.
        # הכלי עומד בה בלי חיתוך: גוף חסום ב-``MAX_NOTE_CHARS``, בלי שרשורים, רחוק מ-``OUTPUT_BYTE_BUDGET``.
        meta={**note_view.tool_meta(note_page), **answer_size.declared_size_meta()},
    )
    def show_note(
        ctx: Context,
        note_id: str,
        layout_debug: Annotated[bool, Field(description=_LAYOUT_DEBUG_PARAM_DOC)] = False,
        section: Annotated[str | None, Field(description=_SHOW_NOTE_SECTION_DOC)] = None,
        query: Annotated[str | None, Field(description=_SHOW_NOTE_QUERY_DOC)] = None,
        # **``list[Any]`` ולא ``list[SectionMark | QueryMark]``**, כמו ``edits`` של ``codekeeper_multi_edit_file``
        # (הנימוק שם): ה-SDK בודק רק שזו רשימה, והגוף מאמת כל פריט ועונה ``invalid_mark`` עם האינדקס — בלי להדהד
        # את הערך. הסכימה של פריט נגזרת מהמודלים שהגוף מאמת לפיהם (``handlers.MARK_JSON_SCHEMA``). ``None`` — "לא
        # נשלח", כמו ``section`` ו-``query``; רשימה ריקה שנשלחה היא ``missing_marks``.
        marks: Annotated[
            list[Any] | None,
            Field(description=_SHOW_NOTE_MARKS_DOC, json_schema_extra=_marks_item_schema),
        ] = None,
    ) -> dict:
        user_id = current_user_id(ctx)
        return handlers.show_note(
            backend, user_id, note_id=note_id, is_admin=is_admin_user(user_id),
            can_write=has_write_scope(ctx), layout_debug=layout_debug, section=section, query=query,
            marks=marks,
        )

    # **העריכה מהתצוגה נשמרת דרך כלי שרק הדף מפעיל** (``_meta.ui.visibility: ["app"]``, ראו
    # ``note_view.app_tool_meta``): Claude מסתיר אותו מהמודל ומעביר אליו רק קריאות מהדף. הגוף
    # של השמירה הוא של ``codekeeper_note_str_replace`` (``handlers._write_note_body``), והשער של
    # ``codekeeper_show_note`` (``handlers._readable_note``) — לא מסלול כתיבה שלישי. ``require_write``
    # כמו כל כלי כתיבה, ו-``_REPLACE_IN_PLACE_TOOL``: שמירה חוזרת עם אותו hash אחרי שמירה שהצליחה
    # היא ``conflict``, לא no-op, ולכן הכלי אינו אידמפוטנטי.
    @mcp.tool(
        name="codekeeper_note_view_save",
        description=(
            "Save the body of ONE sticky note edited in the note view (the MCP App of "
            "codekeeper_show_note). The view calls it; agents edit notes with "
            "codekeeper_note_str_replace or codekeeper_update_note. Replaces the whole body. "
            "expected_content_sha256 (required) is the note.content_sha256 the view received: if "
            "the note changed since, the answer is conflict and nothing is written. The previous "
            "body is kept as a version, as with every note edit through this server."
        ),
        annotations=_REPLACE_IN_PLACE_TOOL,
        meta=note_view.app_tool_meta(note_page),
    )
    def note_view_save(ctx: Context, note_id: str, content: str, expected_content_sha256: str) -> dict:
        require_write(ctx)  # reject a read-only token before touching anything
        user_id = current_user_id(ctx)
        return handlers.save_note_from_view(
            backend, user_id, note_id=note_id, content=content,
            expected_content_sha256=expected_content_sha256, is_admin=is_admin_user(user_id),
        )

    # **השער של הפתק הוא של ``codekeeper_get_note``, ומאותו קוד** (``handlers._readable_note``):
    # פתק של משתמש אחר, ופתק ריפו למי שאינו אדמין, עונים ``not_found`` ושום דבר לא נכתב.
    # לכן הכלי אינו ב-``_ADMIN_TOOLS``: משתמש רגיל מגיב על הפתקים שלו. שם הכותב מגיע
    # מהחיבור (``connected_client_name``) ולא מפרמטר, כדי שהמודל לא יכתוב אותו בקריאה —
    # וזו עדיין הצהרה של הלקוח, ולא זיהוי מאומת (ה-docstring של ``client_identity``).
    @mcp.tool(
        name="codekeeper_comment_note",
        description=(
            "Comment on a sticky note, in a thread under it — how the user and agents discuss a "
            "note without editing it. Without thread_id: start a new thread (body required). With "
            "thread_id: answer in that thread; answering a resolved thread reopens it unless "
            "reopen=false. thread_id + resolve=true: close the thread, with an optional closing "
            "summary in body. working_on is required on every call, closing included — the task "
            "you are on now. blocks_on_user=true marks a comment your work is stopped on until the "
            "user answers — only then, not on every comment. "
            "Your name is not a parameter: it comes from your connection. Read the threads with "
            'codekeeper_get_note (part="threads" for every thread in full). A note you cannot '
            "read answers not_found and nothing is written. A thread holds up to "
            f"{note_threads.MAX_COMMENTS_PER_THREAD} comments (then thread_full) and a bounded "
            "total size (then thread_too_long): continue in a new thread. Requires write "
            "permission. The answer is read back from the database: comment.body_sha256 is the "
            "SHA-256 hex of the stored body's UTF-8 bytes (null when it could not be read back), "
            "and author.client is the name you are shown under (null: an unnamed agent). "
            # המשפט המשותף לכל כלי שכותב קובץ או גוף — ההערה מעל ``_WRITE_HASH_SCOPE_DOC``.
            + _WRITE_HASH_SCOPE_DOC
        ),
        annotations=_WRITE_TOOL,
    )
    def comment_note(
        ctx: Context,
        note_id: str,
        working_on: Annotated[str, Field(description=_WORKING_ON_PARAM_DOC)],
        body: Annotated[str | None, Field(description=_COMMENT_BODY_PARAM_DOC)] = None,
        thread_id: Annotated[str | None, Field(description=_COMMENT_THREAD_ID_PARAM_DOC)] = None,
        resolve: Annotated[bool, Field(description=_RESOLVE_PARAM_DOC)] = False,
        reopen: Annotated[bool, Field(description=_REOPEN_PARAM_DOC)] = True,
        blocks_on_user: Annotated[bool, Field(description=_BLOCKS_ON_USER_PARAM_DOC)] = False,
        # ``StrictInt | None`` — הנימוק בפרמטר של ``codekeeper_edit_file``.
        expected_unicode_escapes: Annotated[
            StrictInt | None, Field(description=_COMMENT_ESCAPES_DOC)
        ] = None,
    ) -> dict:
        require_write(ctx)
        user_id = current_user_id(ctx)
        return handlers.comment_note(
            backend,
            user_id,
            note_id=note_id,
            working_on=working_on,
            body=body,
            thread_id=thread_id,
            resolve=resolve,
            reopen=reopen,
            blocks_on_user=blocks_on_user,
            client=connected_client_name(ctx),
            is_admin=is_admin_user(user_id),
            expected_unicode_escapes=expected_unicode_escapes,
        )

    # **תזכורת לפתק: שני כלים, ולא אחד עם דגל ביטול** — כדי שלכל אחד יהיו האנוטציות הנכונות לו
    # (קביעה מחליפה ואינה אידמפוטנטית; ביטול מוחק ואידמפוטנטי — ההערות מעל ``_REPLACE_IN_PLACE_TOOL``
    # ומעל ``_UPDATE_IN_PLACE_TOOL``), וכדי שלא יהיה צירוף סותר של ביטול עם זמן לדחות. המחיר הוא שם
    # כלי נוסף בבלוק ה-``instructions`` וב-``tools/list``, ונמדד: הבלוק נשאר בתוך התקרה
    # (``tests/test_mcp_instructions.py``). **השער הוא של ``codekeeper_get_note``, ומאותו קוד**
    # (``handlers._readable_note``), לפני כל כתיבה — גם בביטול — ולכן שני הכלים אינם ב-``_ADMIN_TOOLS``.
    # אין להם גוף טקסט, ולכן אין ``expected_unicode_escapes`` (החריגים ב-``tests/test_mcp_server_build.py``).
    # התזכורת שנקבעת כאן היא בדיוק המסמך שהוובאפ כותב (``note_reminder_store``), והשולח של הוובאפ
    # שולח אותה כשמגיע מועדה — לא דרך ``push_events``.
    @mcp.tool(
        name="codekeeper_set_note_reminder",
        description=(
            "Set a reminder on a sticky note: when it is due, the user gets the same notification as "
            "for a reminder set in the web app — a push notification if they enabled notifications "
            "there, and in any case under the bell on the site. Do not promise the user a message on "
            "their phone. A note has one reminder: setting one replaces the current one, and replaced "
            "says which (null: there was none). Give the time in exactly one way: in_minutes from now, "
            "or local_time with time_zone. Never guess a time zone — if you do not know the user's, "
            "use in_minutes or ask them. A past time, or more than "
            f"{reminder_time.REMINDER_MAX_DAYS} days ahead, is refused (time_in_past carries the "
            "server's time). The answer is the reminder as stored: reminder.remind_at in UTC, "
            "local_time when you passed time_zone, and in_seconds until it is due — check them against "
            "what you meant. Any note codekeeper_get_note returns can take a reminder, archived ones "
            "included; any other answers not_found and nothing is written. Cancel with "
            "codekeeper_cancel_note_reminder. Requires write permission."
        ),
        annotations=_REPLACE_IN_PLACE_TOOL,
    )
    def set_note_reminder(
        ctx: Context,
        note_id: str,
        # ``StrictInt | None`` — הנימוק בפרמטר של ``codekeeper_edit_file``, ובהערה מעל ``StrictInt``.
        in_minutes: Annotated[StrictInt | None, Field(description=_REMINDER_IN_MINUTES_DOC)] = None,
        local_time: Annotated[str | None, Field(description=_REMINDER_LOCAL_TIME_DOC)] = None,
        time_zone: Annotated[str | None, Field(description=_REMINDER_TIME_ZONE_DOC)] = None,
    ) -> dict:
        require_write(ctx)  # reject a read-only token before touching anything
        user_id = current_user_id(ctx)
        return handlers.set_note_reminder(
            backend, user_id, note_id=note_id, in_minutes=in_minutes, local_time=local_time,
            time_zone=time_zone, is_admin=is_admin_user(user_id),
        )

    @mcp.tool(
        name="codekeeper_cancel_note_reminder",
        description=(
            "Cancel the reminder on a sticky note, so no notification comes for it. cancelled is the "
            "reminder that was cancelled, or null when the note had none — then nothing changed, so "
            "check that you sent the right note_id. A note you cannot read with codekeeper_get_note "
            "answers not_found and nothing is cancelled. Requires write permission."
        ),
        annotations=_UPDATE_IN_PLACE_TOOL,
    )
    def cancel_note_reminder(ctx: Context, note_id: str) -> dict:
        require_write(ctx)  # reject a read-only token before touching anything
        user_id = current_user_id(ctx)
        return handlers.cancel_note_reminder(
            backend, user_id, note_id=note_id, is_admin=is_admin_user(user_id))

    # החיפוש **אינו** אדמין: הוא ``user_id``-scoped ולכן יכול להחזיר רק
    # פתקים של הקורא עצמו, ומשתמש רגיל אינו יכול ליצור פתק ריפו מלכתחילה.
    # ``is_admin`` עובר בכל זאת, כי פגיעה בתגובה נושאת תוכן (הקטע), והוא יוצא
    # רק על פתק ש-``codekeeper_get_note`` היה מחזיר — פתק ריפו לאדמין בלבד.
    @mcp.tool(
        name="codekeeper_search_notes",
        description=(
            "Find your sticky notes across the places a note can sit: a file, a board, or a "
            "file in a mirrored repository. Matches part of the title, case-insensitively. Set "
            "search_content=true to ALSO match the note body — needed to find the many notes "
            "that carry no title at all, and slower because no index covers the body. Notes the "
            "user moved to the archive are left out unless include_archived=true. Each hit says "
            "where the note sits, with exactly the arguments the matching list tool needs "
            "(file_name, board_id, or repo_name + repo_path) and carries the note's id — read "
            "the note itself with codekeeper_get_note; hits carry no body. With "
            "search_content=true thread comments are searched too: a hit matched in a comment "
            "carries thread_match (thread_id, status, a short snippet), even when the body "
            "matched too — read the thread with codekeeper_get_note, part=\"threads\", "
            "thread_id. searched_threads=false: comments were not searched. An archived hit "
            "says target=archive and has no list tool: it left its board or file, so read it "
            "by id."
        ),
        annotations=_READ_ONLY_TOOL,
    )
    def search_notes(
        ctx: Context,
        query: str,
        limit: Annotated[int | None, Field(description=_SEARCH_NOTES_LIMIT_DOC)] = None,
        search_content: bool = False,
        include_archived: bool = False,
    ) -> dict:
        user_id = current_user_id(ctx)
        return handlers.search_notes(
            backend,
            user_id,
            query=query,
            is_admin=is_admin_user(user_id),
            limit=limit,
            search_content=search_content,
            include_archived=include_archived,
        )

    if repo_backend is not None:
        _register_repo_tools(mcp, repo_backend)
        _register_docs_tools(mcp, repo_backend)

    # **אחרי ההתקנה והרישום, ולא בבנאי**: אם הכלי הווירטואלי ברשימה ידוע רק
    # אחרי ``instrument_mcp_server``. ה-SDK קורא את הערך בכל ``initialize``
    # (``create_initialization_options``), וכאן עוד לא הוגשה אף בקשה.
    missing_tool = MISSING_CAPABILITY_TOOL_NAME if lists_missing_capability_tool else None
    instructions = build_instructions(
        docs_repos=docs_handlers.served_docs_repos(),
        batch_item_cap=mcp.batch_item_cap(),
        missing_capability_tool=missing_tool,
        mirrored=repo_backend is not None,
    )
    mcp.set_instructions(instructions)
    tool_names = {tool.name for tool in mcp._tool_manager.list_tools()}
    if missing_tool:
        tool_names.add(missing_tool)
    _warn_if_instructions_exceed_cap(instructions, tool_names)

    return mcp


def _register_repo_tools(mcp: FastMCP, repo_backend: Any) -> None:
    """Admin-only, read-only repo-browser tools (Phase D).

    Every body calls require_admin FIRST (fail-closed) — the tools/list hiding
    in AdminAwareFastMCP is visibility only. Names must stay in _ADMIN_TOOLS.
    """

    @mcp.tool(
        name="codekeeper_list_repos",
        description="[Admin] List the mirrored repositories (metadata only).",
        annotations=_READ_ONLY_TOOL,
    )
    def list_repos(ctx: Context, limit: int = 50) -> dict:
        require_admin(ctx)
        return repo_handlers.list_repos(repo_backend, limit=limit)

    @mcp.tool(
        name="codekeeper_list_repo_tree",
        description=(
            "[Admin] List paths in a mirrored repo; include_stats=true adds size "
            "and line count. Paginated, with an optional subdirectory/ref filter; "
            "paths only, no content. Set "
            "include_stats=true to also get an `entries` list with each path's "
            "byte size and line count, so you can tell a 40-line file from a "
            "2,400-line one before reading it. `lines` comes from the code index "
            "and is null when a file was never indexed; `lines_commit_sha` says "
            "which commit it was counted at, because the index is refreshed by "
            "the webapp's sync rather than by this service. A page that does not fit "
            f"{answer_size.OUTPUT_BYTE_BUDGET} bytes as sent is refused whole as "
            "page_too_large (bytes, max, per_page) — ask again with a smaller per_page."
        ),
        annotations=_READ_ONLY_TOOL,
        # תקרת התשובה, מוצהרת ב-``tools/list`` ואכופה בכלי עצמו (``answer_size``).
        meta=answer_size.declared_size_meta(),
    )
    def list_repo_tree(
        ctx: Context,
        repo: str,
        path: str | None = None,
        ref: Annotated[str | None, Field(description=_REF_PARAM_DOC)] = None,
        page: int = 1,
        per_page: int = 200,
        include_stats: bool = False,
    ) -> dict:
        require_admin(ctx)
        return repo_handlers.list_repo_tree(
            repo_backend,
            repo=repo,
            path=path,
            ref=ref,
            page=page,
            per_page=per_page,
            include_stats=include_stats,
        )

    @mcp.tool(
        name="codekeeper_get_repo_file",
        description=(
            "[Admin] Read a mirrored repo file: a line range (lines), a symbol "
            "map (outline), or the whole file. On sync_in_progress, "
            "retry after retry_after seconds — the file may exist. " + _RANGE_DOC
            # התקרה יושבת בסוף, אחרי הסבר הטווח, ולא לפניו — וכשהיא הופיעה
            # ראשונה היא נקראה יחד עם "instead of the whole file" כאילו הטווח
            # עוקף אותה. עכשיו הוא באמת עוקף, אבל **שתי תקרות שונות**, ולכן
            # שני המספרים חייבים להופיע: סוכן שקיבל ``too_large`` צריך לדעת
            # אם ``lines`` יעזור לו או שהקובץ מעבר לגבול בכל מקרה.

            # התיאור הסביר איך לקרוא טווח, ולא **מאיפה משיגים את המספר**.
            # סוכן שעבד מול המראה יום שלם משך קבצים שלמים כדי להפנות לכלל
            # בודד, וביקש כלי אאוטליין שכבר היה קיים — כלומר לא כלי חסר
            # אלא כלי שלא נמצא. המשפט מתאר את הצעד הבא ולא את האפשרות,
            # ויושב כאן, לפני ``outline=true``, כי שני המשפטים הם שתי
            # התשובות לאותה שאלה: "אני לא יודע איפה בקובץ זה".
            # ``line`` הוא **מספר בודד**, ו-``lines`` דורש זוג: ראו
            # ``handlers.normalize_line_range``, שמחזיר ``invalid_line_range``
            # על כל אורך שאינו 2 (נמדד: ``172`` ו-``[172]`` שניהם נדחים).
            # ולכן הדוגמה נקובה במפורש ולא נאמרת כ"בנה טווח סביבו" — תיאור
            # שקורא לשורה החוזרת "הטווח" שולח את הקורא לקריאה שנדחית.
            + " When you do not know where in the file your target sits, "
            "codekeeper_search_repo returns a `line` for every match — a single "
            "number, so read around it with lines=[line - 20, line + 20], or "
            "lines=[line, line] for that one line."
            # **הפירוט על השפות ועל הסינון יושב בתיאורי הפרמטרים** ``outline``
            # ו-``symbol`` (‏``_OUTLINE_PARAM_DOC`` / ``_SYMBOL_PARAM_DOC``),
            # ולא כאן — הנימוק המלא שם. מה שכן חייב להישאר כאן הוא **ההפניה
            # אליהם**: סוכן שקורא רק את תיאור הכלי ולא יֵדע ש-``symbol=``
            # קיים הוא בדיוק הכשל שהפירוט ההוא נכתב כדי למנוע, רק במיקום
            # אחר. הפניה זו נאכפת בטסט.
            + " Set outline=true for a map instead of content: every definition "
            "with its start and end line, so you can follow up with an exact "
            "lines= range — the outline and symbol parameters say which "
            "languages have a map and how to narrow it. "
            # ``A file type with no map`` ולא ``Anything else``: הניסוח הקודם
            # בא מיד אחרי רשימת השפות, ולכן "else" היה ברור. כאן הרשימה כבר
            # אינה מעליו, ו"anything else" היה מאבד את מה שהוא מתייחס אליו.
            "A file type with no map returns status no_outline. "
            "Size "
            "limits differ by mode: 500KB for a whole file, 10MB with lines or "
            "outline; a file over 50000 symbols returns status no_outline with "
            "reason too_many_symbols and no partial list. "
            "Binary files return metadata only."
        ),
        annotations=_READ_ONLY_TOOL,
        # תקרת התשובה, מוצהרת ב-``tools/list`` ואכופה בכלי עצמו (``answer_size``).
        meta=answer_size.declared_size_meta(),
    )
    def get_repo_file(
        ctx: Context,
        repo: str,
        path: str,
        ref: Annotated[str | None, Field(description=_REF_PARAM_DOC)] = None,
        lines: StrictLines | None = None,
        outline: Annotated[bool, Field(description=_OUTLINE_PARAM_DOC)] = False,
        symbol: Annotated[str | None, Field(description=_SYMBOL_PARAM_DOC)] = None,
        page: int = 1,
        per_page: int = repo_handlers.OUTLINE_PER_PAGE_DEFAULT,
    ) -> dict:
        require_admin(ctx)
        read = repo_handlers.get_repo_file(
            repo_backend,
            repo=repo,
            path=path,
            ref=ref,
            lines=lines,
            outline=outline,
            symbol=symbol,
            page=page,
            per_page=per_page,
        )
        # התקציב חל על התשובה ולא על הקריאה, שמשותפת לכלי הסעיפים ולבאץ'. אותה
        # פונקציה עונה על פריט קובץ ב-``codekeeper_read_batch``.
        return repo_handlers.fit_file_answer(read, ranged=lines is not None, repo=repo, path=path, ref=ref)

    @mcp.tool(
        name="codekeeper_search_repo",
        # **שני דברים בתיאור הזה נאכפים בבדיקה, וכל ניסוח מחדש חייב לשמור
        # עליהם:** מה חוזר בכל פגיעה, ומשפט שאומר מה הצעד הבא איתו
        # (``codekeeper_get_repo_file`` עם ``lines=[line - 20, line + 20]``).
        # הפער שנולד ממנו ``test_the_descriptions_name_the_search_to_range_chain``
        # היה תיאור שפירט *מה חוזר* בלי לומר *מה לעשות עם זה*.
        description=(
            "[Admin] Text-search inside a mirrored repo. Returns hits with path, "
            "line and a short snippet; context_lines=N (0-10) adds the lines "
            "around each hit. The next step on a hit is codekeeper_get_repo_file "
            "on that path with lines=[line - 20, line + 20] — the passage, not "
            "the file. The query is literal: no character is special, and "
            "leading/trailing whitespace counts, so \"    return\" finds the "
            "indented line (regex=true for a pattern). Case is ignored unless "
            "case_sensitive=true. `count` is how many hits came back. `total` is "
            "how many exist in what was searched, and appears only when exact; "
            "when counting stopped early the reply carries `total_at_least` and "
            "`truncation_reason` instead. Vendored and compiled code "
            "(node_modules, *.bundle.js, *.min.js, *.min.css, *.map, "
            "codemirror.local.js) is skipped by default, so zero results does not mean the string is "
            "absent; include_vendored=true searches it too. A folder that is "
            "not skipped by default can be left out with "
            "file_pattern=\":(exclude)<folder>\"."
        ),
        annotations=_READ_ONLY_TOOL,
        # תקרת התשובה, מוצהרת ב-``tools/list`` ואכופה בכלי עצמו (``answer_size``).
        meta=answer_size.declared_size_meta(),
    )
    def search_repo(
        ctx: Context,
        repo: str,
        query: str,
        # **כל משפט כאן הוא טענה על גיט, לא על הקוד שלנו.** הערך עובר כמו
        # שהוא ל-``git grep`` כ-pathspec אחד (``search_with_git_grep``), ולכן
        # הבעלים של ההתנהגות הוא גיט. המקור: ערך ``pathspec`` ב-
        # ``Documentation/glossary-content.txt`` של git ``v2.43.0`` — "'*'
        # and '?' _can_ match directory separators", ו-``**`` מיוחד רק תחת
        # ``:(glob)``. כל צורה שהתיאור נוקב בה, כולל ``docs/**/*.html`` שמחמיץ,
        # נמדדה על git 2.43.0 ומקובעת מול מראה אמיתית ב-
        # ``tests/test_mcp_search_total.py`` (הסעיף על ``file_pattern``), כדי
        # ששדרוג גיט שמשנה אותה יפיל את ה-CI ולא את הסוכנים.
        file_pattern: Annotated[
            str | None,
            Field(
                description=(
                    "One git pathspec that narrows which paths are searched, "
                    "from the repo root. A folder path covers everything under "
                    "it: \"docs\". `*` crosses folders: \"*.html\" finds .html "
                    "files at any depth, and \"docs/*.html\" finds them anywhere "
                    "under docs. `**` is not special here, so \"docs/**/*.html\" "
                    "misses files directly in docs. \":(exclude)assets/vendor\" "
                    "searches everything except that folder. The query ignores "
                    "case by default, but this pattern does not: use "
                    "\":(icase)*.html\" to ignore it. One pattern per call. It "
                    "only narrows: vendored code and secret paths stay out even "
                    "when the pattern matches them (include_vendored=true brings "
                    "vendored code back)."
                )
            ),
        ] = None,
        max_results: int = 50,
        context_lines: StrictInt = 0,
        case_sensitive: Annotated[
            bool,
            Field(
                description=(
                    "false (the default) ignores case, so Config matches "
                    "config. true matches case exactly. It applies with "
                    "regex=true as well, and to `total` — a match the flag "
                    "excludes is not counted either."
                )
            ),
        ] = False,
        include_vendored: Annotated[
            bool,
            Field(
                description=(
                    "false (the default) skips vendored and compiled code — "
                    "node_modules at any depth, plus *.bundle.js, *.min.js, "
                    "*.min.css, *.map and codemirror.local.js — in both the results and the `total`. "
                    "true searches it as well. Those files stay readable through "
                    "codekeeper_get_repo_file either way; this only decides "
                    "what the search looks at."
                )
            ),
        ] = False,
        regex: Annotated[
            bool,
            Field(
                description=(
                    "false (the default) matches the query literally. true reads it "
                    "as a POSIX extended regular expression — use it when you mean "
                    "`.` as any-char or `|` as alternation, and expect "
                    "error `invalid_pattern` when git rejects the pattern."
                )
            ),
        ] = False,
    ) -> dict:
        require_admin(ctx)
        return repo_handlers.search_repo(
            repo_backend,
            repo=repo,
            query=query,
            file_pattern=file_pattern,
            max_results=max_results,
            context_lines=context_lines,
            regex=regex,
            case_sensitive=case_sensitive,
            include_vendored=include_vendored,
        )

    # **נקרא כאן, בזמן הרישום**: אותה תשובה ש-``call_tool`` מסרב לפיה לפני
    # השקילה, כך שהגוף והשער אינם יכולים להחזיק שתי תקרות שונות.
    item_cap = mcp.batch_item_cap()

    @mcp.tool(
        name=read_batch.TOOL_NAME,
        description=_READ_BATCH_DESCRIPTION,
        # ``readOnlyHint: True`` מפורש — בלעדיו ``_declares_write`` (fail-closed)
        # היה שולח את הבאץ' לתור הכתיבה של העובד היחיד, מאחורי כל שמירה.
        annotations=_READ_ONLY_TOOL,
        # Claude Code שומר לקובץ תשובה שעוברת את הסף שלו ומחליף אותה בנתיב;
        # בלי ההצהרה הזו באץ' של סבב ריוויו היה מגיע כקובץ ולא להקשר. הערך
        # והנימוק ליחידות — ליד ``answer_size.DECLARED_MAX_RESULT_CHARS``.
        meta=answer_size.declared_size_meta(),
    )
    def read_batch_items(
        ctx: Context,
        items: Annotated[
            list[Any],
            Field(
                description=_READ_BATCH_ITEMS_DOC,
                # הסכימה של פריט נגזרת מהמודלים שהגוף מאמת לפיהם (``read_batch``),
                # ולכן ה-SDK מקבל כאן ``list[Any]``: פריט פגום נענה כ-``invalid_item``
                # של אותו פריט, ולא מפיל את הקריאה כולה בשגיאת ולידציה.
                json_schema_extra={"items": read_batch.ITEM_JSON_SCHEMA},
            ),
        ],
    ) -> dict:
        # ``def`` ולא ``async def``, בכוונה: ``add_tool`` מעביר גוף סינכרוני
        # ל-``asyncio.to_thread`` — חוט אחד של מאגר הקריאות, שגודלו נגזר
        # ממכסת הזיכרון — והבאץ' רץ כולו בחוט הזה, בלי חוטים פנימיים.
        require_admin(ctx)
        return read_batch.read_batch(
            repo_backend,
            items,
            item_cap=item_cap,
            entered_at=read_batch.ENTERED_AT.get(),
        )


def _register_docs_tools(mcp: FastMCP, repo_backend: Any) -> None:
    """Public, read-only docs tool — return ONE RST section instead of a whole file.

    NOT admin-gated: the body calls ``current_user_id`` (identity only, fail-closed on
    no token), never ``require_admin`` / ``require_write``, and the name is deliberately
    kept OUT of ``_ADMIN_TOOLS``. Reads via ``repo_backend`` (the mirror) like the repo
    tools, but serves public documentation to any authenticated user.
    """

    @mcp.tool(
        name=docs_handlers.SECTION_TOOL_NAME,
        description=(
            "Read ONE section from a CodeKeeper documentation file — RST or "
            "Markdown — instead of the whole file. Prefer this for ONE section: it "
            "comes with navigation (breadcrumb, direct subsections, prev/next "
            "siblings). For a whole file: whole_document=true, paged; admins can also "
            "batch files with codekeeper_read_batch or read one with "
            "codekeeper_get_repo_file. Call with NO `section` to get the page's table "
            "of contents (heading tree; `max_depth` keeps only its top levels) and "
            "pick one. Which repo serves which paths, "
            "in which format, is per-repo — see the `path` parameter. `ref` is a git "
            "ref (default: repo default branch). Page a long section or file with "
            "`offset`/`max_chars`: while truncated is true, continue from "
            "next_offset. Never returns a bare 'not found': a missing "
            "section returns the TOC + suggestions; a duplicate heading returns "
            "candidates with breadcrumbs. See the `section` parameter for how a "
            "heading is matched — identifier shortcuts (K11, U3) and headings that "
            "carry backticks."
        ),
        annotations=_READ_ONLY_TOOL,
        # תקרת התשובה, מוצהרת ב-``tools/list`` ואכופה בכלי עצמו (``answer_size``).
        meta=answer_size.declared_size_meta(),
    )
    def docs_get_section(
        ctx: Context,
        path: Annotated[str, Field(description=_DOCS_PATH_PARAM_DOC)],
        section: Annotated[str | None, Field(description=_SECTION_PARAM_DOC)] = None,
        include_subsections: bool = True,
        max_chars: int = 12000,
        offset: int = 0,
        repo: str | None = None,
        ref: Annotated[str | None, Field(description=_REF_PARAM_DOC)] = None,
        # ``StrictInt`` — אותה צורה בדיוק כמו ``max_depth`` של ``codekeeper_get_file``.
        max_depth: Annotated[StrictInt | None, Field(description=_DOCS_MAX_DEPTH_DOC)] = None,
        # ``bool`` רגיל ולא strict, כמו ``toc`` של ``codekeeper_get_file`` וכל דגל אחר כאן:
        # ``"true"`` מומר ל-``True``, כי בדגל ההמרה קוראת את מה שהקורא התכוון אליו
        # (ההערה מעל ``StrictInt`` ב-``handlers.py``). ברירת המחדל ``False`` היא התשובה
        # של לפני הפרמטר.
        whole_document: Annotated[bool, Field(description=_WHOLE_DOCUMENT_DOC)] = False,
    ) -> dict:
        current_user_id(ctx)  # מזהה בלבד — public, בלי require_admin
        return docs_handlers.docs_get_section(
            repo_backend,
            path=path,
            section=section,
            include_subsections=include_subsections,
            max_chars=max_chars,
            offset=offset,
            max_depth=max_depth,
            repo=repo,
            ref=ref,
            whole_document=whole_document,
        )


async def _healthz(_request):
    # ``webapp_url``: ``configured`` / ``missing`` / ``invalid`` — בלי הערך, כי הנתיב פטור מאימות. בלי כתובת
    # תקינה השירות רץ במצב PAT בלבד (``create_app`` ב-``mcp_server/app.py``), וזה הסימון שזה קורה.
    from webapp_url import webapp_url_status  # מודול שורש טהור, בייבוא עצל — כמו sticky_notes_target בקובץ הזה

    return JSONResponse(
        {"status": "ok", "service": "codekeeper-mcp", "webapp_url": webapp_url_status().state}
    )


def build_app(
    backend: Any,
    token_store: Any = None,
    *,
    auth_provider: Any = None,
    auth_settings: Any = None,
    consent_routes: Any = None,
    repo_backend: Any = None,
    name: str = "CodeKeeper",
    max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
    rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE,
    public_url: str | None = None,
):
    """Build the authenticated Streamable-HTTP ASGI app.

    Two auth modes:
    - OAuth (auth_provider + auth_settings given): the SDK mounts the OAuth
      endpoints and verifies via provider.load_access_token — which also accepts
      PATs, so Claude Code and Claude.ai both work. ``consent_routes`` are mounted.
    - PAT-only (fallback): the custom ``PATAuthMiddleware`` guards the app.

    ``public_url`` — the service's public base (``MCP_SERVER_URL``), for the host
    in the upload and download commands that the tool descriptions show.
    """
    oauth = auth_provider is not None and auth_settings is not None
    # **One limiter for the service.** Built here, once, and handed to the MCP
    # transport (``call_tool``), to ``PUT /api/agent/upload`` and to
    # ``GET /api/agent/download``: an upload and the save that consumes it are two
    # calls from the same per-identity quota, and a download is one more. A second
    # instance for a route would have multiplied what one identity may send.
    rate_limiter = ToolRateLimiter(rate_limit_per_minute)
    mcp = build_mcp(
        backend,
        name=name,
        auth_provider=auth_provider if oauth else None,
        auth_settings=auth_settings if oauth else None,
        repo_backend=repo_backend,
        tool_rate_limiter=rate_limiter,
        public_url=public_url,
        max_request_bytes=max_request_bytes,
    )
    app = mcp.streamable_http_app()  # Starlette app exposing POST/GET /mcp
    # Drain analytics on ASGI shutdown, before uvicorn's event loop closes.
    attach_shutdown_drain(app)
    # Size and install the read pool at ASGI startup, and emit the capacity
    # line from there. **After ``attach_shutdown_drain``, on purpose:** the
    # wrapper attached last is the outermost, so the pool exists before the
    # SDK's session manager starts, and at shutdown the PostHog drain — which
    # uses ``asyncio.to_thread`` — still runs on a live pool before this
    # wrapper exits. The capacity line used to be emitted right here, after
    # ``build_mcp``, and that ordering was the fix for #3393: before
    # ``FastMCP.__init__`` nothing had configured logging and the record was
    # dropped where it stood. The lifespan runs later still, so that property
    # is kept — and the line now describes a pool that exists rather than one
    # it expected.
    attach_read_pool(app)
    # Unauthenticated health endpoint for the hosting platform.
    app.router.routes.append(Route("/healthz", _healthz, methods=["GET"]))
    # GET /api/agent/primer. Authenticates INSIDE its own handler, in both modes:
    # in OAuth mode the SDK's RequireAuthMiddleware wraps only the /mcp mount, so
    # a route appended here would otherwise be served with no auth at all. It is
    # handed the same verifier the MCP transport uses — never a second one.
    app.router.routes.append(
        agent_primer_route(
            backend,
            token_store=token_store,
            auth_provider=auth_provider if oauth else None,
        )
    )
    # PUT /api/agent/upload — the primer's twin: it authenticates inside its own
    # handler too (a valid token; not the ``write`` scope — the docstring of
    # ``mcp_server/uploads.py`` says why), with the same verifier, and draws on the
    # same rate limiter as the tools. In PAT mode its path is exempt from
    # ``PATAuthMiddleware`` below, so that a 401 there is the route's own — with
    # ``Connection: close`` — in both modes. ``tests/test_mcp_uploads.py`` holds
    # every registered route to a 401 without a token, except a closed list.
    app.router.routes.append(
        agent_upload_route(
            backend,
            token_store=token_store,
            auth_provider=auth_provider if oauth else None,
            rate_limiter=rate_limiter,
        )
    )
    # GET /api/agent/download — the upload's mirror (``mcp_server/downloads.py``): the same
    # in-handler authentication with the same verifier, a valid token in any scope (a
    # download is a read), the same rate limiter, and in PAT mode the same exemption from
    # ``PATAuthMiddleware`` below, so a 401 there is the route's own in both modes.
    app.router.routes.append(
        agent_download_route(
            backend,
            token_store=token_store,
            auth_provider=auth_provider if oauth else None,
            rate_limiter=rate_limiter,
        )
    )
    # Request-body cap for every route, in both auth modes (#3431). Added
    # before ``PATAuthMiddleware`` on purpose: ``add_middleware`` inserts at the
    # front of the stack (``starlette/applications.py``, Starlette 1.6.0), so the
    # middleware added last is the outermost — the PAT check stays outside, and an
    # unauthenticated oversized POST is a 401 before it is a 413. In OAuth mode
    # the SDK's auth wraps only the ``/mcp`` mount, so here the cap is the
    # outermost app-level layer: it refuses a declared 20MB body before any
    # credential is looked at, and hands a declared body under the cap on
    # *unread*, so the SDK's 401 still comes without a byte of it read
    # (SEC-001 in the seven-PR review; the drain that remains, for a body with
    # no declared length, is bounded by the cap and by a deadline —
    # ``mcp_server/limits.py``). ``/healthz`` is a GET, and GET is not a
    # method the cap looks at, so a spoofed ``Content-Length`` there is not a
    # 413; both modes pin that in ``tests/test_mcp_limits.py``.
    #
    # Since mcp 1.29.0 the SDK has a body cap of its own on ``/mcp`` too, inside
    # the session manager and so inside the auth layer in both modes; ``build_mcp``
    # hands it this same number (see ``max_request_body_size`` there). Equal caps
    # mean this one answers first, with its reason, because it is the outer one.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=max_request_bytes)
    if oauth:
        for route in consent_routes or []:
            app.router.routes.append(route)
    else:
        app.add_middleware(
            PATAuthMiddleware,
            token_store=token_store,
            exempt_paths=EXEMPT_PATHS | {UPLOAD_PATH, DOWNLOAD_PATH},
        )
    logger.info(
        "mcp request limits: body <= %d bytes (413 %s), tool calls <= %s per identity "
        "per minute (%s); /healthz sits outside both; uploads (%s) count against the same "
        "quota, <= %d pending per identity, each kept %ds; downloads (%s) count against it too",
        max_request_bytes,
        BODY_TOO_LARGE,
        rate_limit_per_minute if rate_limit_per_minute > 0 else "unlimited",
        RATE_LIMITED,
        UPLOAD_PATH,
        MAX_PENDING_UPLOADS,
        UPLOAD_TTL_SECONDS,
        DOWNLOAD_PATH,
    )
    return app
