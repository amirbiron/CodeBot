"""``scripts/measure_latest_page_sort.py`` — נבדק, ולא רק נכתב.

הסקריפט משנה פרמטרים של השרת כולו (תקרת המיון, והמנוע לזמן המדידה), ולכן שלושה דברים חייבים לקרות
**לפני** שהוא נוגע במסד: הוא מסרב לכל כתובת שאין בה בדיוק מארח מקומי אחד, הוא רץ בלי התצורה של הבוט,
והוא לא מדפיס את הכתובת — שיכולה לשאת סיסמה. ואחרי שהתקרה הוחלפה, היא חוזרת גם כשמשהו נכשל. והצורה
"קודם" שהוא מודד נגזרת מהצינור שהקוד שולח, ולכן היא נבדקת מול ``_latest_per_file_page`` עצמו. בלי
מונגו: המדידה עצמה משנה את השרת, ולא רצה ב-CI שמריץ במקביל — ``MongoClient`` מוחלף בדמה שרושמת פקודות.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database.repository import _latest_per_file_page  # noqa: E402
from scripts import measure_latest_page_sort as measure  # noqa: E402

SCRIPT = ROOT / "scripts" / "measure_latest_page_sort.py"
SECRET = "pw9zq"


def _run(uri: str, tmp_path: Path) -> subprocess.CompletedProcess:
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path)}
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), uri],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
    )


def test_a_remote_host_is_refused_before_anything_connects(tmp_path):
    proc = _run(f"mongodb://u:{SECRET}@cluster0.example.net:27017/", tmp_path)
    output = proc.stdout + proc.stderr

    assert proc.returncode != 0
    assert "סירוב" in output, output[-2000:]
    assert SECRET not in output


def test_runs_without_the_bot_config_and_never_prints_the_uri(tmp_path):
    proc = _run(f"mongodb://u:{SECRET}@127.0.0.1:1/", tmp_path)
    output = proc.stdout + proc.stderr

    assert SECRET not in output, "הסיסמה שבכתובת הודפסה"
    # 2 הוא "אין חיבור" — כלומר הייבוא עבר בלי ``BOT_TOKEN`` והגיע עד השרת. קריסה בייבוא יוצאת ב-1.
    assert proc.returncode == 2, output[-2000:]
    assert "אין חיבור למונגו" in proc.stdout, output[-2000:]


def test_the_legacy_shape_moves_only_the_projection_back_after_the_group():
    sent = _latest_per_file_page({"user_id": 7, "is_active": True, "$text": {"$search": "def"}},
                                 sort={"updated_at": -1}, limit=20,
                                 projection={"_id": 1, "file_name": 1, "updated_at": 1})
    legacy = measure._legacy(sent)

    names = [next(iter(stage)) for stage in legacy]
    assert names[:5] == ["$match", "$sort", "$group", "$replaceRoot", "$project"], names
    assert legacy[4] == sent[1], "ההיטלה עצמה לא השתנתה — רק המקום שלה"
    assert sorted(map(repr, legacy)) == sorted(map(repr, sent)), "אותם שלבים בדיוק"


def test_a_pipeline_that_already_folds_is_measured_as_it_is():
    sent = _latest_per_file_page({"user_id": 7, "is_active": True}, sort={"updated_at": -1}, limit=20,
                                 projection={"file_name": 1})
    assert measure._legacy(sent) == sent


def test_the_early_shape_moves_the_projection_of_a_folding_match_before_the_sort():
    sent = _latest_per_file_page({"user_id": 7, "is_active": True}, sort={"updated_at": -1}, limit=20,
                                 projection={"_id": 0, "file_name": 1})
    early = measure._early(sent)

    names = [next(iter(stage)) for stage in early]
    assert names[:5] == ["$match", "$project", "$sort", "$group", "$replaceRoot"], names
    projection = early[1]["$project"]
    assert projection.get("file_name") == 1 and projection.get("version") == 1, projection


def test_the_early_shape_leaves_a_pipeline_that_is_already_early():
    sent = _latest_per_file_page({"user_id": 7, "is_active": True, "$text": {"$search": "def"}},
                                 sort={"updated_at": -1}, limit=20, projection={"file_name": 1})
    assert measure._early(sent) == sent


# ------------------------------------------------------------- איזו כתובת מתקבלת (סקירת #3754)

REFUSED = {
    # ``urlsplit(uri).hostname`` מחזיר כאן ``localhost`` — המארח הראשון בלבד.
    "רשימת-מארחים": "mongodb://localhost:27017,remote.example:27017/?replicaSet=rs0",
    "srv-מקומי": "mongodb+srv://localhost/",
    "srv-עם-סיסמה": f"mongodb+srv://u:{SECRET}@cluster0.example.net/",
    "מרוחק": f"mongodb://u:{SECRET}@cluster0.example.net:27017/",
    # ``InvalidURI`` של pymongo מצטט כאן את קטע המארחים — עם הסיסמה.
    "פסול-עם-סיסמה": f"mongodb://u:{SECRET}@local/host:1/",
}


@pytest.mark.parametrize("uri", list(REFUSED.values()), ids=list(REFUSED))
def test_only_a_single_local_host_is_accepted_and_the_refusal_never_quotes_the_uri(monkeypatch, uri):
    monkeypatch.setattr(sys, "argv", ["measure_latest_page_sort.py", uri])
    with pytest.raises(SystemExit) as refused:
        measure._uri()
    assert str(refused.value.code).startswith("סירוב"), refused.value.code
    assert SECRET not in str(refused.value.code)


def test_an_srv_uri_is_refused_before_pymongo_resolves_it(monkeypatch):
    """``parse_uri`` מבצע שאילתות DNS על ``mongodb+srv://``. הסירוב קודם לו, ולכן הוא לא נקרא בכלל."""
    import pymongo.uri_parser

    def _must_not_parse(*_args, **_kwargs):
        raise AssertionError("parse_uri נקרא על כתובת srv")

    monkeypatch.setattr(pymongo.uri_parser, "parse_uri", _must_not_parse)
    monkeypatch.setattr(sys, "argv", ["measure_latest_page_sort.py", "mongodb+srv://localhost/"])
    with pytest.raises(SystemExit):
        measure._uri()


@pytest.mark.parametrize("uri", ["mongodb://127.0.0.1:27017", f"mongodb://u:{SECRET}@localhost:27018/?authSource=admin"])
def test_a_single_local_host_is_accepted(monkeypatch, uri):
    monkeypatch.setattr(sys, "argv", ["measure_latest_page_sort.py", uri])
    assert measure._uri() == uri


# ------------------------------------------------------- התקרה חוזרת גם כשמשהו נכשל (סקירת #3754)

PREVIOUS_CAP = 104_857_600


class _FakeAdmin:
    def __init__(self, calls: list) -> None:
        self.calls = calls

    def command(self, name, value, **kwargs):
        self.calls.append((name, kwargs))
        if name == "getParameter":
            return {"internalQueryMaxBlockingSortMemoryUsageBytes": PREVIOUS_CAP}
        return {"ok": 1.0}


def _fake_client_class(*, fail_drops: set):
    """``MongoClient`` מזויף: רושם את הפקודות לשרת, ונכשל במחיקת המסד בניסיונות שב-``fail_drops`` (1 = הראשונה)."""
    state = {"calls": [], "drops": 0, "closed": False, "kwargs": None}

    class _FakeClient:
        def __init__(self, uri, **kwargs):
            state["kwargs"] = kwargs
            self.admin = _FakeAdmin(state["calls"])

        def drop_database(self, name):
            state["drops"] += 1
            state["calls"].append(("drop", {"name": name}))
            if state["drops"] in fail_drops:
                raise RuntimeError(f"drop {state['drops']} failed")

        def __getitem__(self, name):
            return SimpleNamespace(name=name)

        def close(self):
            state["closed"] = True

    return _FakeClient, state


def _run_main_with(monkeypatch, client_class):
    import pymongo

    for key, value in {"DISABLE_DB": "1", "BOT_TOKEN": "x", "MONGODB_URL": "mongodb://127.0.0.1:27017"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "argv", ["measure_latest_page_sort.py"])
    monkeypatch.setattr(pymongo, "MongoClient", client_class)
    return measure.main()


def _cap_restored(calls: list) -> bool:
    sets = [kw for name, kw in calls if name == "setParameter" and "internalQueryMaxBlockingSortMemoryUsageBytes" in kw]
    return bool(sets) and sets[-1]["internalQueryMaxBlockingSortMemoryUsageBytes"] == PREVIOUS_CAP


def test_a_failed_first_drop_still_restores_the_cap_and_fails_the_run(monkeypatch):
    client_class, state = _fake_client_class(fail_drops={1})

    with pytest.raises(RuntimeError, match="drop 1 failed"):
        _run_main_with(monkeypatch, client_class)

    assert _cap_restored(state["calls"]), state["calls"]
    assert state["closed"]


def test_a_failed_final_drop_still_restores_the_cap_and_fails_the_run(monkeypatch):
    client_class, state = _fake_client_class(fail_drops={2})
    monkeypatch.setattr(measure, "_seed", lambda db: (_ for _ in ()).throw(RuntimeError("seed failed")))

    with pytest.raises(RuntimeError, match="drop 2 failed"):
        _run_main_with(monkeypatch, client_class)

    assert _cap_restored(state["calls"]), state["calls"]
    assert state["closed"]


def test_the_client_connects_only_to_the_host_in_the_uri(monkeypatch):
    client_class, state = _fake_client_class(fail_drops={1})
    with pytest.raises(RuntimeError):
        _run_main_with(monkeypatch, client_class)
    assert state["kwargs"].get("directConnection") is True


# ------------------------------------------------------------ קורא שלא שלח צינור (סקירת #3754)

class _AggregateOnly:
    def aggregate(self, pipeline, **_kwargs):
        return []


def _db():
    return SimpleNamespace(code_snippets=_AggregateOnly())


def test_a_caller_that_fails_before_sending_a_pipeline_is_reported_not_swallowed():
    def _fails_early(_repo):
        raise RuntimeError("before aggregate")

    assert measure._record_pipeline(_fails_early, _db()) == (None, "RuntimeError")


def test_a_caller_that_never_aggregates_is_reported():
    assert measure._record_pipeline(lambda _repo: None, _db()) == (None, "לא נקרא aggregate")


def test_a_failure_after_the_pipeline_was_sent_is_part_of_the_measurement():
    def _fails_late(repo):
        repo.manager.collection.aggregate([{"$match": {}}])
        raise RuntimeError("292")

    assert measure._record_pipeline(_fails_late, _db()) == ([{"$match": {}}], None)
