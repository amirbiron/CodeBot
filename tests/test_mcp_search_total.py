"""‏``total`` ב-``codekeeper_search_repo`` — המספר שהיה שווה תמיד ל-``count``.

**הבאג שהקובץ הזה שומר עליו.** השדה ``total`` הוחזר כ-``len(results)``
אחרי החיתוך, ולכן ``max_results=3`` נתן ``count: 3, total: 3`` בין אם יש
בריפו שלוש התאמות ובין אם אלפיים. זו אינה רק אי-נוחות: באותו שרת,
``query=`` של ``codekeeper_get_file`` מחזיר בשדה בעל אותו שם את הסך
האמיתי — כלומר סוכן שלמד את המשמעות בכלי אחד מייחס אותה לשני, ומסיק
שמצא את כל המופעים.

**החוזה שנבדק כאן:** אם ``total`` קיים — הוא מדויק. כשהספירה נקטעת אין
``total`` כלל, ובמקומו ``total_at_least`` ו-``truncation_reason``.

**ולמה הבדיקות עוברות דרך הכלי ולא דרך המנוע.** הפער חי בין השכבות:
המנוע עצר מוקדם בכוונה, ``repo_backend`` חישב ``total`` ממה שקיבל, ושתי
ההחלטות נכונות כל אחת לחוד. רק הקריאה המלאה — שרת MCP אמיתי מעל
``RepoBackend`` אמיתי מעל מראת git אמיתית — מראה את התוצאה.

הריפו, המראה וכל קלט/פלט יושבים תחת ``tmp_path`` בלבד.
"""

import json
import shutil
import subprocess

import pytest

pytest.importorskip("mcp")

from services.git_mirror_service import SEARCH_COUNT_CEILING  # noqa: E402

_GIT = shutil.which("git")
requires_git = pytest.mark.skipif(_GIT is None, reason="git is not installed")

_USER = 1

# מחרוזת שלא תופיע בטעות בשום מקום אחר בקורפוס.
_N = "ZQNEEDLE"


def _run(*args, cwd):
    subprocess.run(args, cwd=str(cwd), check=True, capture_output=True)


def _lines(needle_count: int, *, filler: str = "plain line") -> str:
    """קובץ עם מספר מופעים ידוע, ושורות רגילות ביניהם.

    השורות שביניהן חשובות: הן מה שהופך ``context_lines`` לבדיקה אמיתית,
    שאם ההקשר היה נספר כהתאמה — המספר היה משתנה.
    """
    out = []
    for i in range(needle_count):
        out.append(f"{filler} {i}a")
        out.append(f"{_N} hit {i}")
        out.append(f"{filler} {i}b")
    return "\n".join(out) + "\n"


def _build(tmp_path, files: dict, monkeypatch):
    """שרת MCP אמיתי מעל ``RepoBackend`` אמיתי מעל מראה אמיתית.

    אותה צורת בנייה כמו ב-``tests/test_mcp_additive_params.py``: ריפו
    עובד תחת ``tmp_path``, ומשם ``clone --mirror`` — זה המבנה שהשירות
    מצפה לו (``<base>/<repo>.git``).
    """
    import mcp_server.auth as auth
    import mcp_server.server as srv
    import services.repo_search_service as rss
    from mcp_server.repo_backend import RepoBackend
    from services.git_mirror_service import GitMirrorService

    work = tmp_path / "work"
    work.mkdir()
    for name, body in files.items():
        target = work / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    _run(_GIT, "init", "-q", "-b", "main", ".", cwd=work)
    _run(_GIT, "add", "-A", cwd=work)
    _run(
        _GIT, "-c", "user.email=t@t", "-c", "user.name=t",
        "commit", "-qm", "init", cwd=work,
    )
    _run(_GIT, "clone", "-q", "--mirror", str(work), str(tmp_path / "repo.git"), cwd=tmp_path)

    # **המראה מוזרקת דרך המפעל, ולא מוצבת אחרי הבנייה.**
    # ‏``RepoSearchService.__init__`` קורא ל-``get_mirror_service()``, וזה
    # בונה ``GitMirrorService()`` בברירת המחדל — ‏``REPO_MIRROR_PATH`` או
    # ‏``/var/data/repos`` — ועושה לו ``mkdir`` כבר בבנאי. הצבה של
    # ‏``git_service`` אחרי הבנייה מאחרת את המועד: התיקייה כבר נוצרה, וב-CI
    # שרץ בלי הרשאת כתיבה ל-``/var/data`` הבנאי פשוט זורק ``PermissionError``.
    # קיבוע המפעל הוא מה שמונע את הבנייה הזו מלכתחילה.
    mirror = GitMirrorService(base_path=str(tmp_path))
    monkeypatch.setattr(rss, "get_mirror_service", lambda: mirror)
    # חגורה שנייה, לפי כלל ה-IO של הריפו: גם אם מסלול כלשהו כן יבנה מראה
    # בברירת מחדל, היא תיפול תחת ``tmp_path`` ולא על דיסק אמיתי.
    monkeypatch.setenv("REPO_MIRROR_PATH", str(tmp_path / "unused-default"))
    search = rss.RepoSearchService(db=None)

    monkeypatch.setenv("ENVIRONMENT", "production")
    # הזהות מגיעה מהטוקן, והאדמיניות מ-``config.ADMIN_USER_IDS``. הקיבוע
    # הוא על **המקור** ולא על השער, כדי שהשער עצמו ייבדק כמו שהוא — והוא
    # נקרא בכל קריאה ולא נשמר, ולכן זה עובד אחרי שהקונפיג כבר נטען.
    from config import config as _cfg

    monkeypatch.setattr(auth, "current_user_id", lambda ctx=None: _USER)
    monkeypatch.setattr(_cfg, "ADMIN_USER_IDS", [_USER], raising=False)

    mcp = srv.build_mcp(
        object(),
        repo_backend=RepoBackend(db=None, mirror=mirror, search_service=search),
    )
    mcp._request_is_admin = lambda: True
    return mcp


def _payload(result):
    blocks = result[0] if isinstance(result, tuple) else result
    return json.loads(blocks[0].text)


async def _search(mcp, **arguments):
    arguments.setdefault("repo", "repo")
    arguments.setdefault("query", _N)
    return _payload(await mcp.call_tool("codekeeper_search_repo", arguments))


# ===========================================================================
# 1. ‏``total`` אומר כמה יש, לא כמה הוחזרו
# ===========================================================================


@requires_git
async def test_total_counts_every_match_and_not_the_returned_rows(tmp_path, monkeypatch):
    """הבדיקה המרכזית. שבעה מופעים בקובץ אחד, מבקשים שניים.

    **שבעה באותו קובץ בכוונה.** ``git grep -m`` מגביל את ההתאמות לכל
    קובץ לפי ``max_results``, ולכן בבקשה של שניים הוא מדפיס שתיים בלבד —
    ומי שיסתמך על הזרם הזה לספירה יקבל 2. רק מעבר ספירה בלי המגבלה
    מחזיר 7.
    """
    mcp = _build(tmp_path, {"src/a.py": _lines(7)}, monkeypatch)

    out = await _search(mcp, max_results=2)

    assert out["ok"] is True
    assert out["count"] == 2
    assert out["total"] == 7
    assert out["truncated"] is True
    assert out["truncation_reason"] == "max_results"
    assert "total_at_least" not in out


@requires_git
async def test_total_spans_files(tmp_path, monkeypatch):
    mcp = _build(
        tmp_path,
        {"src/a.py": _lines(3), "src/b.py": _lines(4), "docs/c.md": _lines(5)},
        monkeypatch,
    )

    out = await _search(mcp, max_results=2)

    assert out["count"] == 2
    assert out["total"] == 12


@requires_git
async def test_nothing_truncated_means_an_exact_total_and_no_extra_keys(tmp_path, monkeypatch):
    """תוספתיות: חיפוש צר מחזיר בדיוק את מה שהחזיר קודם.

    ‏``total == count`` כאן אינו הבאג — הוא פשוט האמת, כי כל המופעים
    הוחזרו. מה שנבדק הוא שלא נוספו שדות לתשובה שלמה.
    """
    mcp = _build(tmp_path, {"src/a.py": _lines(3)}, monkeypatch)

    out = await _search(mcp, max_results=50)

    assert out["count"] == 3
    assert out["total"] == 3
    assert out["truncated"] is False
    assert "total_at_least" not in out
    assert "truncation_reason" not in out


@requires_git
async def test_zero_matches_is_a_success_with_total_zero(tmp_path, monkeypatch):
    mcp = _build(tmp_path, {"src/a.py": _lines(3)}, monkeypatch)

    out = await _search(mcp, query="NOTHINGHERE")

    assert out["ok"] is True
    assert out["count"] == 0
    assert out["total"] == 0
    assert out["truncated"] is False


# ===========================================================================
# 2. כשהספירה נקטעת — אין ``total``
# ===========================================================================


@requires_git
async def test_above_the_ceiling_there_is_no_total_only_a_lower_bound(tmp_path, monkeypatch):
    """יותר מופעים מהתקרה: ``total_at_least`` בדיוק בגובה התקרה.

    הקובץ נבנה עם מופע אחד יותר מהתקרה, כדי שהתשובה לא תוכל להיות
    נכונה במקרה.
    """
    mcp = _build(
        tmp_path,
        {"big.txt": "".join(f"{_N} {i}\n" for i in range(SEARCH_COUNT_CEILING + 1))},
        monkeypatch,
    )

    out = await _search(mcp, max_results=2)

    assert "total" not in out
    assert out["total_at_least"] == SEARCH_COUNT_CEILING
    assert out["truncated"] is True
    assert out["truncation_reason"] == "count_ceiling"


@requires_git
async def test_timeout_reports_a_lower_bound_and_says_so(tmp_path, monkeypatch):
    """timeout אמיתי במסלול אמיתי, בלי להמתין באמת.

    תקציב הזמן הוא של **שני** המעברים יחד, ולכן אפס שניות עוצר את
    החיפוש לפני הכול — וזה בדיוק הקצה שנבדק: אין ``total``, ויש סיבה.
    """
    import services.repo_search_service as rss

    mcp = _build(tmp_path, {"src/a.py": _lines(7)}, monkeypatch)
    monkeypatch.setattr(rss, "CONTENT_SEARCH_TIMEOUT_SECONDS", 0)

    out = await _search(mcp, max_results=2)

    assert "total" not in out
    assert out["total_at_least"] >= 0
    assert out["truncated"] is True
    assert out["truncation_reason"] == "timeout"


@requires_git
async def test_a_cut_count_never_reports_less_than_what_it_returned(tmp_path, monkeypatch):
    """‏``total_at_least`` הוא חסם תחתון — ולכן לעולם לא קטן מ-``count``."""
    import services.git_mirror_service as gms

    mcp = _build(tmp_path, {"src/a.py": _lines(7)}, monkeypatch)
    # מעבר הספירה נקטע מיד, לפני שספר ולו קובץ אחד.
    monkeypatch.setattr(gms, "GREP_COUNT_MAX_FILES", 0)

    out = await _search(mcp, max_results=2)

    assert "total" not in out
    assert out["total_at_least"] == out["count"] == 2
    assert out["truncation_reason"] == "count_output_limit"


@requires_git
async def test_a_sync_between_the_two_passes_does_not_move_the_ground(tmp_path, monkeypatch):
    """שני המעברים על אותו קומיט, גם כשהענף זז באמצע.

    ה-autosync מושך עדכונים בזמן שקריאות רצות, ובלי נעילה — כלומר הענף
    באמת יכול לזוז בין מעבר התוצאות למעבר הספירה. הבדיקה מכריחה בדיוק
    את זה: קומיט חדש עם עוד מופעים נמשך למראה **בין** שני המעברים.

    ‏``total`` חייב לתאר את העץ שהתוצאות הגיעו ממנו, ולכן 7 ולא 12.
    הכתיבה כולה על העותק שתחת ``tmp_path``.
    """
    from services.git_mirror_service import GitMirrorService

    mcp = _build(tmp_path, {"src/a.py": _lines(7)}, monkeypatch)
    original = GitMirrorService._count_matches_with_git_grep

    def _sync_then_count(self, **kwargs):
        work = tmp_path / "work"
        (work / "src" / "b.py").write_text(_lines(5), encoding="utf-8")
        _run(_GIT, "add", "-A", cwd=work)
        _run(
            _GIT, "-c", "user.email=t@t", "-c", "user.name=t",
            "commit", "-qm", "more", cwd=work,
        )
        _run(_GIT, "fetch", "-q", cwd=tmp_path / "repo.git")
        return original(self, **kwargs)

    monkeypatch.setattr(GitMirrorService, "_count_matches_with_git_grep", _sync_then_count)

    out = await _search(mcp, max_results=2)

    assert out["total"] == 7


@requires_git
async def test_the_count_timeout_is_enforced_on_the_wait_itself(tmp_path, monkeypatch):
    """תהליך שלא מדפיס כלום — והספירה עדיין חוזרת בזמן.

    ``readline`` חוסם עד שיש פלט, ולכן בדיקת שעון **אחרי** הקריאה אינה
    שווה דבר בדיוק במקרה שבשבילו היא קיימת: סריקה ארוכה שאינה מדפיסה
    שורה. הבדיקה מחליפה את התהליך בכזה שרק ישן, ומוודאת שהחזרה היא לפי
    תקציב הזמן ולא לפי סיום התהליך.

    **זו בדיקה של המנגנון ולא של החוזה**, ולכן היא היחידה כאן שקוראת
    למתודה ישירות: אין דרך לגרום ל-``git`` להשתתק לפי דרישה דרך הכלי.
    """
    import subprocess as sp
    import sys
    import time

    import services.git_mirror_service as gms

    svc = gms.GitMirrorService(base_path=str(tmp_path))
    real_popen = sp.Popen

    def _silent_popen(cmd, **kwargs):
        return real_popen([sys.executable, "-c", "import time; time.sleep(30)"], **kwargs)

    monkeypatch.setattr(gms.subprocess, "Popen", _silent_popen)

    started = time.monotonic()
    out = svc._count_matches_with_git_grep(
        repo_path=tmp_path,
        query=_N,
        ref="HEAD",
        case_sensitive=True,
        regex=False,
        pathspec=[],
        timeout=1,
    )
    elapsed = time.monotonic() - started

    assert out["complete"] is False
    assert out["truncation_reason"] == "timeout"
    # התהליך היה ישן 30 שניות. חסם של 5 הוא רחב דיו כדי לא להבהב על מכונת
    # CI עמוסה, וצר דיו כדי ליפול אם ההמתנה אינה מוגבלת בכלל.
    assert elapsed < 5


def test_the_argv_guard_refuses_anything_that_is_not_git():
    """השומר שמאמת את ה-argv לפני ההרצה.

    הוא אינו מחטא ערכים — ניקוי תווים היה שובר שאילתות לגיטימיות כמו
    ``dict[`` — אלא מאמת שהתוכנית היא ``git`` ליטרלי ושכל ארגומנט הוא
    מחרוזת בלי ``NUL``. בלי בדיקה כזאת שומר הוא הצהרה, לא התנהגות.
    """
    from services.git_mirror_service import _require_git_argv

    assert _require_git_argv(["git", "grep", "-c", "needle"]) is None
    assert _require_git_argv([]) is not None
    assert _require_git_argv(["rm", "-rf", "/"]) is not None
    assert _require_git_argv(["git", 5]) is not None
    assert _require_git_argv(["git", "a\0b"]) is not None


@requires_git
async def test_an_exhausted_budget_never_starts_a_search(tmp_path, monkeypatch):
    """תקציב הזמן אחד לשלושת השלבים, ולא אחד לכל שלב.

    קיבוע ה-ref הוא תת-תהליך בפני עצמו, וקודם הוא רץ עם timeout משלו
    **מחוץ** לתקציב — כלומר קריאה שהובטח לה חסם של עשר שניות יכלה
    להחזיק חוט עשרים. היום השעון מתחיל לפניו, וכשלא נשאר זמן לא נפתח
    שום תת-תהליך: לא קיבוע, לא איסוף ולא ספירה.

    **מוטציה שמפילה:** להחזיר את ``started`` אל מתחת לקיבוע.
    """
    import services.git_mirror_service as gms
    import services.repo_search_service as rss

    mcp = _build(tmp_path, {"src/a.py": _lines(7)}, monkeypatch)
    monkeypatch.setattr(rss, "CONTENT_SEARCH_TIMEOUT_SECONDS", 0)

    started_a_process = []

    def _forbidden(*a, **k):
        started_a_process.append(a)
        raise AssertionError("תת-תהליך נפתח למרות שהתקציב נגמר")

    monkeypatch.setattr(gms.GitMirrorService, "_validate_ref_with_git", _forbidden)
    monkeypatch.setattr(gms.GitMirrorService, "_run_grep_with_streaming", _forbidden)
    monkeypatch.setattr(gms.GitMirrorService, "_count_matches_with_git_grep", _forbidden)

    out = await _search(mcp, max_results=2)

    assert started_a_process == []
    assert out["ok"] is True
    assert "total" not in out
    assert out["total_at_least"] == 0
    assert out["truncated"] is True
    assert out["truncation_reason"] == "timeout"


def _damage_blob(tmp_path, path: str, *, delete: bool) -> None:
    """מוטציה על **העותק** שתחת ``tmp_path``: בלוב אחד נמחק או מושחת.

    המראה נוצרת ב-``clone --mirror`` מקומי של ריפו זעיר, ולכן האובייקטים
    שלה רופפים (loose) ולא ארוזים — אפשר לגעת בקובץ של בלוב בודד.
    נמדד על git 2.43: בלוב **חסר** מדפיס ``error: ... unable to read``,
    מדלג על הקובץ ויוצא ב-0; בלוב **מושחת** מדפיס ``fatal: ... is
    corrupt`` ויוצא ב-128 — אחרי שכבר הדפיס את ההתאמות שקדמו לו.
    """
    mirror = tmp_path / "repo.git"
    # ‏``git grep`` רב-חוטי כברירת מחדל (``grep.threads`` = מספר הליבות),
    # ו-``die()`` על הבלוב הפגום יכול להקדים את הדפסת הקבצים שלפניו או
    # לאחר אותה. חוט אחד = סדר סריקה קבוע = תוצאה קבועה. הקונפיג הוא של
    # המראה שתחת ``tmp_path`` בלבד — לא של הפקודה בקוד הייצור.
    _run(_GIT, "config", "grep.threads", "1", cwd=mirror)
    sha = subprocess.run(
        [_GIT, "rev-parse", f"refs/heads/main:{path}"],
        cwd=str(mirror), check=True, capture_output=True, text=True,
    ).stdout.strip()
    obj = mirror / "objects" / sha[:2] / sha[2:]
    assert obj.is_file(), "האובייקט אינו רופף — ההנחה על clone מקומי נשברה"
    # git יוצר אובייקטים רופפים ב-``0444``. כתיבה **לתוך** הקובץ עוברת רק
    # ל-root (שמתעלם מביטי ההרשאה) — ב-CI, שרץ כמשתמש רגיל, היא נופלת
    # ב-``PermissionError``. מחיקה תלויה בהרשאת התיקייה בלבד, ולכן
    # "מחק וכתוב קובץ חדש" עובד לכל משתמש ומייצר בדיוק את אותו מצב.
    obj.unlink()
    if not delete:
        obj.write_bytes(b"garbage")


# ===========================================================================
# 2ב. כשל של המנוע באמצע הזרם
# ===========================================================================


@requires_git
async def test_an_engine_failure_after_partial_results_is_never_a_clean_answer(
    tmp_path, monkeypatch
):
    """‏``git grep`` שמת באמצע — אחרי שכבר הדפיס התאמות.

    המנוע מחזיר את מה שנאסף יחד עם ``error``, כדי לא לזרוק התאמות
    אמיתיות. השומר ב-``repo_backend`` בדק ``error and not results`` —
    כלומר בדיוק את המקרה הזה הוא הניח לעבור הלאה כתשובה **תקינה**:
    ``ok: true``, ``truncated: false``, ובלי ``total`` ובלי
    ``total_at_least``. ההשמטה השקטה שה-PR הזה בא לסלק, בתוכו.

    הכשל אמיתי: בלוב מושחת במראה, ולא דמה. ``src/a.py`` נסרק לפני
    ``src/b.py``, ולכן ההתאמות שלו כבר בחוץ כשגיט נופל.
    """
    mcp = _build(
        tmp_path,
        {"src/a.py": _lines(2), "src/b.py": _lines(3), "src/c.py": _lines(4)},
        monkeypatch,
    )
    _damage_blob(tmp_path, "src/b.py", delete=False)

    out = await _search(mcp, max_results=50)

    assert out["ok"] is True
    assert [r["path"] for r in out["results"]] == ["src/a.py", "src/a.py"]
    assert "total" not in out
    assert out["total_at_least"] == 2
    assert out["truncated"] is True
    assert out["truncation_reason"] == "search_failed"


@requires_git
async def test_a_partial_failure_during_a_sync_says_retry_instead(tmp_path, monkeypatch):
    """אותו כשל, אבל sync רץ — אז "נסה שוב" עדיף על עמוד חלקי מעץ שזז."""
    from mcp_server.repo_backend import RepoBackend

    mcp = _build(
        tmp_path,
        {"src/a.py": _lines(2), "src/b.py": _lines(3)},
        monkeypatch,
    )
    _damage_blob(tmp_path, "src/b.py", delete=False)
    monkeypatch.setattr(RepoBackend, "_sync_running", lambda self, repo: True)

    out = await _search(mcp, max_results=50)

    assert out["ok"] is False
    assert out["error"] == "sync_in_progress"
    assert out["retry_after"] > 0


@requires_git
async def test_an_unreadable_object_costs_the_exact_total_even_when_git_exits_zero(
    tmp_path, monkeypatch
):
    """בלוב **חסר**: git מדלג עליו, מתלונן ב-stderr — ויוצא ב-0.

    קוד היציאה לבדו היה מכריז על סריקה שלמה ו-``total`` מדויק שחסר בו
    קובץ. מה שתופס את זה הוא ה-stderr המנוקז: שורת ``error:`` פירושה
    שהסריקה אינה שלמה, בשני המעברים.

    **מוטציה שמפילה:** להסיר את ``drain.reports_errors()`` מהתנאים.
    """
    mcp = _build(
        tmp_path,
        {"src/a.py": _lines(2), "src/b.py": _lines(3), "src/c.py": _lines(4)},
        monkeypatch,
    )
    _damage_blob(tmp_path, "src/b.py", delete=True)

    out = await _search(mcp, max_results=50)

    assert out["ok"] is True
    assert {r["path"] for r in out["results"]} == {"src/a.py", "src/c.py"}
    assert "total" not in out
    assert out["total_at_least"] == 6
    assert out["truncated"] is True
    assert out["truncation_reason"] == "count_failed"


# ===========================================================================
# 2ג. הצינור של stderr — #3398
# ===========================================================================

# ילד שמציף את stderr הרבה מעבר לקיבולת הצינור (64KB בלינוקס) **לפני**
# שהוא כותב את הפלט. בלי ניקוז הוא נחסם ב-``write`` ולעולם אינו מגיע
# ל-stdout, ולולאה שמסתכלת רק על stdout ממתינה עד תום התקציב.
_FLOOD = (
    "import sys\n"
    "sys.stderr.write('error: noise\\n' * 20000)\n"
    "sys.stderr.flush()\n"
    "sys.stdout.write({payload!r})\n"
    "sys.stdout.flush()\n"
    "sys.exit({code})\n"
)


def _flooding_popen(payload: str, code: int = 0):
    """‏``Popen`` שמחליף כל פקודה בילד שמציף stderr ואז מדפיס ``payload``."""
    import subprocess as sp
    import sys

    real = sp.Popen

    def _popen(cmd, **kwargs):
        return real([sys.executable, "-c", _FLOOD.format(payload=payload, code=code)], **kwargs)

    return _popen


@requires_git
def test_the_count_pass_drains_stderr_instead_of_deadlocking(tmp_path, monkeypatch):
    """מעבר הספירה מול ילד שמציף stderr: הספירה מסתיימת, ולא ב-timeout.

    **מוטציה שמפילה:** להפוך את ``_StderrDrain.pump`` ל-no-op.
    """
    import time

    import services.git_mirror_service as gms

    monkeypatch.setattr(gms.subprocess, "Popen", _flooding_popen("HEAD:a.py\x005\nHEAD:b.py\x007\n"))
    svc = gms.GitMirrorService(base_path=str(tmp_path))

    started = time.monotonic()
    out = svc._count_matches_with_git_grep(
        repo_path=tmp_path, query=_N, ref="HEAD", case_sensitive=True,
        regex=False, pathspec=[], timeout=5,
    )
    elapsed = time.monotonic() - started

    assert out["counted"] == 12
    # ‏``error:`` בזרם השגיאות — הילד המזייף כותב בדיוק את זה, ולכן הספירה
    # נקראת בכוונה "לא שלמה": זה הכלל שהטסט שמעל מוכיח מול git אמיתי.
    assert out["complete"] is False and out["truncation_reason"] == "count_failed"
    assert elapsed < 4, "הלולאה חיכתה ל-timeout — stderr לא נוקז"


@requires_git
def test_the_results_pass_drains_stderr_instead_of_deadlocking(tmp_path, monkeypatch):
    """אותו ילד מול מעבר התוצאות — הבאג המקורי של #3398."""
    import time

    import services.git_mirror_service as gms

    monkeypatch.setattr(gms.subprocess, "Popen", _flooding_popen("sample.py\n1:alpha\n2:beta\n"))
    svc = gms.GitMirrorService(base_path=str(tmp_path))

    started = time.monotonic()
    res = svc._run_grep_with_streaming(["git", "grep", "-n", "x"], tmp_path, max_results=50, timeout=5)
    elapsed = time.monotonic() - started

    assert [r["line"] for r in res["results"]] == [1, 2]
    assert res["truncation_reason"] != "timeout"
    assert elapsed < 4, "הלולאה חיכתה ל-timeout — stderr לא נוקז"


@requires_git
def test_a_failed_count_logs_the_classified_reason(tmp_path, monkeypatch, caplog):
    """הלוג אומר **למה** הספירה נכשלה, כמו ``_classify_grep_failure`` במעבר התוצאות."""
    import logging

    import services.git_mirror_service as gms

    monkeypatch.setattr(gms.subprocess, "Popen", _flooding_popen("", code=128))
    svc = gms.GitMirrorService(base_path=str(tmp_path))

    with caplog.at_level(logging.WARNING, logger="services.git_mirror_service"):
        out = svc._count_matches_with_git_grep(
            repo_path=tmp_path, query=_N, ref="HEAD", case_sensitive=True,
            regex=False, pathspec=[], timeout=5,
        )

    assert out["complete"] is False
    assert any("search_failed" in r.getMessage() and "error: noise" in r.getMessage() for r in caplog.records)


# ילד שכותב את כל הפלט, סוגר את stderr, ויוצא — בזמן שנכד עדיין מחזיק את
# stdout פתוח. זה מודל דטרמיניסטי של החלון שנמדד במרוץ האמיתי: ‏``select``
# חוזר על EOF של stderr בזמן שכל ה-stdout כבר יושב בבאפר של ``readline``,
# ו-``poll()`` כבר מדווח יציאה. ``break`` באותו רגע זורק את הבאפר;
# ``continue`` מחכה ל-EOF של stdout ומנקז אותו.
#
# הנכד מחזיק 1.5 שניות — **יותר ממחזור ``select`` אחד** (0.5). עם 0.3 המוטציה
# לא נתפסה: ה-``select`` הבא כבר ראה את stdout ב-EOF לפני שהגיע לענף
# ``poll()``, והמרוץ פשוט לא נוצר. נמדד, לא הונח.
_LINGERING_STDOUT = (
    "import os, subprocess, sys\n"
    "sys.stdout.write({payload!r}); sys.stdout.flush()\n"
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(1.5)'],"
    " stderr=subprocess.DEVNULL)\n"
    "os.close(2)\n"
    "sys.exit(0)\n"
)


def _lingering_popen(payload: str):
    import subprocess as sp
    import sys

    real = sp.Popen

    def _popen(cmd, **kwargs):
        return real([sys.executable, "-c", _LINGERING_STDOUT.format(payload=payload)], **kwargs)

    return _popen


@requires_git
def test_the_results_pass_does_not_drop_buffered_output_when_stderr_closes_first(
    tmp_path, monkeypatch
):
    """המרוץ שהניקוז הכניס, ותוקן: EOF של stderr לפני שה-stdout נקרא עד הסוף.

    נמדד על git אמיתי לפני התיקון: 4 מתוך 150 חיפושים על קובץ עם 25
    התאמות חזרו עם **אפס** תוצאות. **מוטציה שמפילה:** ``break`` על
    ``poll() is not None`` בענף ``stdout not in ready``.
    """
    import services.git_mirror_service as gms

    monkeypatch.setattr(gms.subprocess, "Popen", _lingering_popen("sample.py\n1:alpha\n2:beta\n"))
    svc = gms.GitMirrorService(base_path=str(tmp_path))

    res = svc._run_grep_with_streaming(["git", "grep", "-n", "x"], tmp_path, max_results=50, timeout=5)

    assert [r["line"] for r in res["results"]] == [1, 2]
    assert res["truncated"] is False


@requires_git
def test_the_count_pass_does_not_drop_buffered_output_when_stderr_closes_first(
    tmp_path, monkeypatch
):
    """אותו מרוץ במעבר הספירה — שם הוא היה מחזיר ``count_failed`` על ספירה תקינה."""
    import services.git_mirror_service as gms

    monkeypatch.setattr(gms.subprocess, "Popen", _lingering_popen("HEAD:a.py\x005\nHEAD:b.py\x007\n"))
    svc = gms.GitMirrorService(base_path=str(tmp_path))

    out = svc._count_matches_with_git_grep(
        repo_path=tmp_path, query=_N, ref="HEAD", case_sensitive=True,
        regex=False, pathspec=[], timeout=5,
    )

    assert out["counted"] == 12
    assert out["complete"] is True


# ===========================================================================
# 2ד. ``--`` תמיד
# ===========================================================================


@requires_git
def test_both_passes_end_the_options_with_a_double_dash_even_without_a_pathspec(
    tmp_path, monkeypatch
):
    """‏``--`` נוסף גם כשרשימת ה-pathspec ריקה, בשני המעברים.

    ההערה בקוד הבטיחה זאת בזמן שהקוד הוסיף אותו רק בתוך ``if pathspec``.
    ``include_vendored=True`` בלי ``file_pattern`` ובלי החרגות הוא המקרה
    שבו הרשימה באמת ריקה.

    **מוטציה שמפילה:** להחזיר את ``if pathspec:`` סביב ה-``--``.
    """
    import subprocess as sp

    import services.git_mirror_service as gms

    work = tmp_path / "work"
    work.mkdir()
    (work / "a.py").write_text(_lines(25), encoding="utf-8")
    _run(_GIT, "init", "-q", "-b", "main", ".", cwd=work)
    _run(_GIT, "add", "-A", cwd=work)
    _run(_GIT, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init", cwd=work)
    _run(_GIT, "clone", "-q", "--mirror", str(work), str(tmp_path / "repo.git"), cwd=tmp_path)

    seen = []
    real = sp.Popen

    def _recording(cmd, **kwargs):
        seen.append(list(cmd))
        return real(cmd, **kwargs)

    monkeypatch.setattr(gms.subprocess, "Popen", _recording)
    svc = gms.GitMirrorService(base_path=str(tmp_path))

    # 25 מופעים מול מכסת 20 לקובץ: מעבר הספירה חייב לרוץ, ולכן שני
    # ה-argv-ים נרשמים באותה קריאה.
    res = svc.search_with_git_grep(
        "repo", _N, max_results=50, timeout=10, ref="refs/heads/main", include_vendored=True,
    )

    assert res["total_count"] == 25
    grep_calls = [c for c in seen if c[:2] == ["git", "grep"]]
    assert len(grep_calls) == 2, seen
    for cmd in grep_calls:
        assert cmd[-1] == "--", cmd


# ===========================================================================
# 3. מה שהספירה לא סופרת
# ===========================================================================


@requires_git
async def test_context_lines_do_not_change_the_count(tmp_path, monkeypatch):
    """שורת הקשר אינה התאמה — והמספר חייב להיות זהה עם וּבלי הקשר."""
    files = {"src/a.py": _lines(7)}
    mcp = _build(tmp_path, files, monkeypatch)

    plain = await _search(mcp, max_results=2)
    with_ctx = await _search(mcp, max_results=2, context_lines=3)

    assert plain["total"] == with_ctx["total"] == 7
    assert with_ctx["results"][0]["context_before"]


@requires_git
async def test_denied_paths_are_neither_returned_nor_counted(tmp_path, monkeypatch):
    """מדיניות הסודות חלה על הספירה, לא רק על התוצאות.

    שלושה מסלולים באותה בדיקה: קובץ חסום מקונן (``config/.env``), שם
    באותיות גדולות (``SECRETS.YAML``), ותבנית שהגיעה מ-
    ``MCP_REPO_DENYLIST_EXTRA``. אף אחד מהם אינו נספר.
    """
    monkeypatch.setenv("MCP_REPO_DENYLIST_EXTRA", "*.private")
    mcp = _build(
        tmp_path,
        {
            "src/a.py": _lines(3),
            "config/.env": _lines(5),
            "SECRETS.YAML": _lines(4),
            "vault/keys.private": _lines(6),
        },
        monkeypatch,
    )

    out = await _search(mcp, max_results=50)

    assert out["total"] == 3
    assert {r["path"] for r in out["results"]} == {"src/a.py"}


@requires_git
async def test_vendored_code_is_out_of_both_the_results_and_the_count(tmp_path, monkeypatch):
    mcp = _build(
        tmp_path,
        {
            "src/a.py": _lines(3),
            "node_modules/pkg/index.js": _lines(5),
            "web/node_modules/deep/x.js": _lines(6),
        },
        monkeypatch,
    )

    out = await _search(mcp, max_results=50)

    assert out["total"] == 3
    assert {r["path"] for r in out["results"]} == {"src/a.py"}


@requires_git
async def test_include_vendored_brings_it_back_to_both(tmp_path, monkeypatch):
    mcp = _build(
        tmp_path,
        {
            "src/a.py": _lines(3),
            "node_modules/pkg/index.js": _lines(5),
            "web/node_modules/deep/x.js": _lines(6),
        },
        monkeypatch,
    )

    out = await _search(mcp, max_results=50, include_vendored=True)

    assert out["total"] == 14
    assert {r["path"] for r in out["results"]} == {
        "src/a.py",
        "node_modules/pkg/index.js",
        "web/node_modules/deep/x.js",
    }


# קובץ מקומפל לכל דפוס ברשימה, בשורש ובעומק — כל אחד עם מופע אחד, כדי
# שהמספרים יגידו בדיוק מי הוחרג.
_COMPILED = {
    "static/app.bundle.js": _lines(1),
    # החבילה של העורך מכווצת לשורה אחת, ושם הקובץ שלה אינו נגמר ב-``.bundle.js`` או ב-``.min.js``.
    "static/js/codemirror.local.js": _lines(1),
    "static/vendor/lib.min.js": _lines(1),
    "static/css/site.min.css": _lines(1),
    "deep/dist/app.bundle.js.map": _lines(1),
}


@requires_git
async def test_compiled_files_are_out_of_both_the_results_and_the_count(tmp_path, monkeypatch):
    """באנדלים וקבצים ממוזערים — אותה רשימה ואותו מנגנון כמו ``node_modules``.

    המיפוי הראשון ספר קבצים ופספס אותם; מה שקובע הוא שורות תואמות, ובאנדל
    אחד החזיק 64% מהמופעים של ``function``. **מוטציה שמפילה:** להסיר את
    הדפוסים של הקבצים המקומפלים מ-``VENDORED_PATH_GLOBS``.
    """
    # קובץ של מישהו ששמו רק נגמר כמו שם של חבילה — נשאר בחיפוש
    ours = {"src/a.py": _lines(3), "src/notcodemirror.local.js": _lines(2)}
    mcp = _build(tmp_path, {**ours, **_COMPILED}, monkeypatch)

    out = await _search(mcp, max_results=50)

    assert out["total"] == 5
    assert {r["path"] for r in out["results"]} == set(ours)


@requires_git
async def test_include_vendored_brings_compiled_files_back_too(tmp_path, monkeypatch):
    mcp = _build(tmp_path, {"src/a.py": _lines(3), **_COMPILED}, monkeypatch)

    out = await _search(mcp, max_results=50, include_vendored=True)

    assert out["total"] == 3 + len(_COMPILED)
    assert {r["path"] for r in out["results"]} == {"src/a.py", *_COMPILED}


@requires_git
async def test_include_vendored_does_not_unlock_a_secret(tmp_path, monkeypatch):
    """שתי הרשימות נפרדות, וזו הבדיקה שמחזיקה את ההפרדה.

    ``include_vendored`` נוגע בקוד חיצוני בלבד. קובץ סוד נשאר חסום גם
    כשהוא דלוק — אחרת דגל נוחות היה הופך לדגל הרשאה.
    """
    mcp = _build(
        tmp_path,
        {
            "src/a.py": _lines(3),
            "node_modules/pkg/index.js": _lines(5),
            "config/.env": _lines(9),
        },
        monkeypatch,
    )

    out = await _search(mcp, max_results=50, include_vendored=True)

    assert out["total"] == 8
    assert all(r["path"] != "config/.env" for r in out["results"])


@requires_git
async def test_the_per_file_cap_is_reported_and_counted(tmp_path, monkeypatch):
    """הקצה השקט: ``max_results`` לא נגמר, ובכל זאת חסרות התאמות.

    ‏``git grep -m`` מגביל ל-20 התאמות לקובץ (``min(max_results, 20)``),
    ולכן קובץ עם 25 מופעים מחזיר 20 גם כשביקשו 50 — הסריקה מסתיימת
    מעצמה, ושום תקרה שהקורא מכיר לא נגמרה. בלי זיהוי המכסה התשובה הייתה
    ``count: 20, total: 20, truncated: false``, כלומר שקר שלם ושקט.

    **הבדיקה הזאת נוספה אחרי בדיקת מוטציה:** כיבוי ``per_file_cap_hit``
    לא הפיל אף טסט, כי כל שאר המקרים נקטעים ממילא ב-``max_results``.
    """
    mcp = _build(tmp_path, {"src/a.py": _lines(25)}, monkeypatch)

    out = await _search(mcp, max_results=50)

    assert out["count"] == 20
    assert out["total"] == 25
    assert out["truncated"] is True
    assert out["truncation_reason"] == "matches_per_file"


# ===========================================================================
# 3ב. רישיות — מה שהחיפוש הזה לא ידע להבדיל
# ===========================================================================

# ``Config`` ו-``config`` באותו ריפו, ובכוונה גם ``CONFIG`` — שלושה מופעים
# שהתאמה חסרת-רישיות מאחדת לאחד.
_CASE_FILES = {
    "src/upper.py": "class Config:\nCONFIG = 1\n",
    "src/lower.py": "config = {}\nfrom config import x\n",
}


@requires_git
async def test_case_is_ignored_by_default_in_results_and_in_the_count(tmp_path, monkeypatch):
    """ברירת המחדל לא זזה: ``Config`` תופס גם את ``config``.

    זו הבדיקה ששומרת על התאימות — הפרמטר החדש הוא תוספת, ומי שלא מעביר
    אותו מקבל בדיוק את מה שקיבל קודם.
    """
    mcp = _build(tmp_path, _CASE_FILES, monkeypatch)

    out = await _search(mcp, query="Config", max_results=50)

    assert out["total"] == 4
    assert {r["path"] for r in out["results"]} == {"src/upper.py", "src/lower.py"}


@requires_git
async def test_case_sensitive_narrows_both_the_results_and_the_count(tmp_path, monkeypatch):
    """הבדיקה המרכזית של הפרמטר.

    **הספירה חייבת לכבד אותו.** מופע שהדגל מוציא מהתוצאות ועדיין נספר
    היה מייצר בדיוק את הפער ש-``total`` אמור לסגור: מספר שאינו מתאר את
    מה שאפשר לקבל.

    **מוטציה שמפילה:** להסיר את ``case_sensitive`` מהקריאה ב-
    ``repo_backend.search`` — ואז ``git grep`` רץ עם ``-i`` ושתי
    הבדיקות האלה מקבלות את אותו מספר.
    """
    mcp = _build(tmp_path, _CASE_FILES, monkeypatch)

    exact = await _search(mcp, query="Config", max_results=50, case_sensitive=True)

    assert exact["total"] == 1
    assert [r["path"] for r in exact["results"]] == ["src/upper.py"]
    assert exact["results"][0]["snippet"] == "class Config:"

    # והצד השני של אותו מטבע, כדי שהבדיקה לא תעבור על "פחות זה תמיד טוב".
    lower = await _search(mcp, query="config", max_results=50, case_sensitive=True)
    assert lower["total"] == 2
    assert {r["path"] for r in lower["results"]} == {"src/lower.py"}


@requires_git
async def test_case_sensitive_applies_with_regex_too(tmp_path, monkeypatch):
    """הדגל אינו נעצר ב-``-F``.

    ‏``-i`` ו-``-E`` הם שני מתגים נפרדים ב-``git grep``, ולכן אין שום
    ערובה מראש שמי שהעביר את האחד העביר גם את השני — נבדק ולא מונח.
    """
    mcp = _build(tmp_path, _CASE_FILES, monkeypatch)

    loose = await _search(mcp, query="Config|CONFIG", max_results=50, regex=True)
    strict = await _search(
        mcp, query="Config|CONFIG", max_results=50, regex=True, case_sensitive=True
    )

    assert loose["total"] == 4
    assert strict["total"] == 2
    assert {r["path"] for r in strict["results"]} == {"src/upper.py"}


@requires_git
async def test_case_sensitive_does_not_reopen_a_denied_or_vendored_path(tmp_path, monkeypatch):
    """דגל נוחות אינו דגל הרשאה — אותה בדיקה שכבר קיימת ל-``include_vendored``."""
    mcp = _build(
        tmp_path,
        {
            "src/upper.py": "class Config:\n",
            "config/.env": "Config=secret\n",
            "node_modules/pkg/i.js": "Config = 1\n",
        },
        monkeypatch,
    )

    out = await _search(mcp, query="Config", max_results=50, case_sensitive=True)

    assert out["total"] == 1
    assert [r["path"] for r in out["results"]] == ["src/upper.py"]


# ===========================================================================
# 3ג. ``file_pattern`` — מה שהתיאור מבטיח בשם גיט
# ===========================================================================
#
# הפרמטר עבר תמיד כמו שהוא ל-``git grep`` כ-pathspec אחד, אבל לא היה לו
# תיאור, וסוכן שרצה להחריג תיקייה ביקש כלי חדש במקום להשתמש בו. התיאור
# שנוסף מבטיח התנהגויות **של גיט**, ולכן הסעיף הזה עושה שני דברים: בודק
# שהתיאור נוקב בכל צורה בטבלה, ומריץ כל צורה מול מראה אמיתית ובודק את
# התוצאה שנמדדה לה על git 2.43.0. שדרוג גיט שמשנה צורה כלשהי יפיל את
# הטסטים האלה, במקום שהתיאור ימשיך להבטיח אותה לסוכנים.

# קובץ אחד בכל מקום שהצורות נבדלות בו: ישירות תחת ``docs``, בעומק תחתיה,
# בתיקייה שמחריגים, מחוץ לכל אלה, וסיומת באותיות גדולות. מופע אחד בכל
# קובץ, כדי ש-``total`` יגיד בדיוק כמה קבצים נכנסו.
_PATHSPEC_TREE = {
    "docs/a.html": _lines(1),
    "docs/deep/b.html": _lines(1),
    "assets/vendor/lib.js": _lines(1),
    "src/app.js": _lines(1),
    "top.HTML": _lines(1),
}

#: כל צורה שתיאור הפרמטר נוקב בה, והקבצים שנמדד שהיא מחזירה (git 2.43.0).
#: החיפוש עצמו רץ כאן בברירת המחדל, כלומר עם ``-i`` — ולכן ``*.html`` שלא
#: תופס את ``top.HTML`` הוא בדיוק הטענה "השאילתה מתעלמת מרישיות, התבנית לא".
_FILE_PATTERN_FORMS = (
    ("docs", {"docs/a.html", "docs/deep/b.html"}),
    ("*.html", {"docs/a.html", "docs/deep/b.html"}),
    ("docs/*.html", {"docs/a.html", "docs/deep/b.html"}),
    # ``**`` אינו מיוחד בלי ``:(glob)``, והלוכסן שאחריו דורש תיקייה נוספת —
    # ולכן ``docs/a.html`` נשאר בחוץ, בלי שגיאה. זו המלכודת שהתיאור מזהיר ממנה.
    ("docs/**/*.html", {"docs/deep/b.html"}),
    (":(exclude)assets/vendor", {"docs/a.html", "docs/deep/b.html", "src/app.js", "top.HTML"}),
    (":(icase)*.html", {"docs/a.html", "docs/deep/b.html", "top.HTML"}),
)


@requires_git
async def test_the_file_pattern_description_names_every_form_that_is_tested(tmp_path, monkeypatch):
    """התיאור, כפי שהלקוח מקבל אותו ב-``tools/list``, נוקב בכל צורה בטבלה.

    **דרך ``list_tools`` ולא דרך הקובץ.** זה מה שהסוכן קורא, וכוכבית שנבלעה
    בדרך — טקסט עם ``*`` שעבר במקום שפירש אותו כ-Markdown — הייתה מגיעה
    לסוכן כתבנית אחרת. ותיאור הכלי מפנה לפרמטר, כי סוכן שלא יודע שאפשר
    להחריג תיקייה לא יחפש את זה בתיאור של ``file_pattern``.
    """
    mcp = _build(tmp_path, {"src/a.py": _lines(1)}, monkeypatch)

    tool = {t.name: t for t in await mcp.list_tools()}["codekeeper_search_repo"]
    described = tool.inputSchema["properties"]["file_pattern"].get("description") or ""

    for pattern, _found in _FILE_PATTERN_FORMS:
        assert f'"{pattern}"' in described, pattern
    assert 'file_pattern=":(exclude)' in tool.description


@requires_git
@pytest.mark.parametrize(("pattern", "found"), _FILE_PATTERN_FORMS, ids=[p for p, _ in _FILE_PATTERN_FORMS])
async def test_each_described_file_pattern_returns_what_was_measured(tmp_path, monkeypatch, pattern, found):
    """כל צורה מהתיאור מחזירה בדיוק את הקבצים שנמדדו לה — בתוצאות ובספירה."""
    mcp = _build(tmp_path, _PATHSPEC_TREE, monkeypatch)

    out = await _search(mcp, max_results=50, file_pattern=pattern)

    assert {r["path"] for r in out["results"]} == found
    assert out["total"] == len(found)


@requires_git
async def test_a_file_pattern_is_matched_from_the_repo_root(tmp_path, monkeypatch):
    """‏``from the repo root``: תיקייה מקוננת נמצאת רק בנתיב המלא שלה."""
    mcp = _build(tmp_path, _PATHSPEC_TREE, monkeypatch)

    assert (await _search(mcp, max_results=50, file_pattern="deep"))["total"] == 0
    nested = await _search(mcp, max_results=50, file_pattern="docs/deep")
    assert [r["path"] for r in nested["results"]] == ["docs/deep/b.html"]


@requires_git
async def test_one_file_pattern_per_call_a_list_sent_as_text_is_one_path(tmp_path, monkeypatch):
    """‏``One pattern per call``: רשימה שנשלחה כמחרוזת אינה מתפצלת לשתי תבניות.

    היא מגיעה לגיט כנתיב אחד ששמו הוא הטקסט כולו, ולכן אינה תופסת כלום —
    לא ``docs`` ולא ``src``. ובדרך זה גם שומר על #3471 לפרמטר הזה: אילו
    ה-pre-parse של ה-SDK היה הופך את הטקסט לרשימה, הוולידציה הייתה מסרבת
    ולא מחזירה תשובה עם ``total``.
    """
    mcp = _build(tmp_path, _PATHSPEC_TREE, monkeypatch)

    out = await _search(mcp, max_results=50, file_pattern='["docs", "src"]')

    assert out["ok"] is True
    assert out["total"] == 0


@requires_git
async def test_a_file_pattern_only_narrows_and_never_reopens_an_excluded_path(tmp_path, monkeypatch):
    """תבנית שמתאימה לקוד חיצוני או לסוד אינה מחזירה אותם.

    ההחרגות נכנסות לאותה פקודה כ-pathspec שלילי, וגיט מריץ כל נתיב שהתאים
    דרך כל ההחרגות. כלומר אפס כאן אינו "אין קובץ כזה" — ובדיוק בגלל זה
    התיאור אומר את זה. ``include_vendored`` מחזיר את הקוד החיצוני, והסוד
    נשאר בחוץ גם אז.
    """
    mcp = _build(
        tmp_path,
        {
            "src/a.py": _lines(1),
            "static/lib.min.js": _lines(1),
            "config/.env": _lines(1),
        },
        monkeypatch,
    )

    assert (await _search(mcp, max_results=50, file_pattern="static/lib.min.js"))["total"] == 0
    assert (await _search(mcp, max_results=50, file_pattern="config/.env"))["total"] == 0

    vendored = await _search(mcp, max_results=50, file_pattern="static/lib.min.js", include_vendored=True)
    assert [r["path"] for r in vendored["results"]] == ["static/lib.min.js"]
    secret = await _search(mcp, max_results=50, file_pattern="config/.env", include_vendored=True)
    assert secret["total"] == 0
    assert secret["results"] == []


# ===========================================================================
# 4. הספירה אינה נגזרת ממה שביקשו להחזיר
# ===========================================================================


@requires_git
async def test_a_small_max_results_does_not_shrink_the_count(tmp_path, monkeypatch):
    """‏``max_results=1`` על קורפוס גדול — הספירה אינה נעצרת איתו.

    מגבלת הפלט של מעבר התוצאות נגזרת מ-``max_results`` (``*50``), ולכן
    ``max_results=1`` היה עוצר את הקריאה אחרי 50 שורות. הספירה אינה
    קוראת את הזרם ההוא בכלל, ולכן היא אינה כפופה למגבלה — וזה מה שנבדק
    כאן: אותו ``total`` בדיוק לכל ערך של ``max_results``.
    """
    mcp = _build(tmp_path, {f"src/f{i}.py": _lines(30) for i in range(10)}, monkeypatch)

    tiny = await _search(mcp, max_results=1)
    wide = await _search(mcp, max_results=100)

    assert tiny["count"] == 1
    assert wide["count"] == 100
    assert tiny["total"] == wide["total"] == 300
