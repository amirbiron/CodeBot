"""``scripts/measure_latest_page_sort.py`` — נבדק, ולא רק נכתב.

הסקריפט משנה פרמטרים של השרת כולו (תקרת המיון, והמנוע לזמן המדידה), ולכן שלושה דברים חייבים לקרות
**לפני** שהוא נוגע במסד: הוא מסרב למארח שאינו מקומי, הוא רץ בלי התצורה של הבוט, והוא לא מדפיס את
הכתובת — שיכולה לשאת סיסמה. והצורה "קודם" שהוא מודד נגזרת מהצינור שהקוד שולח, ולכן היא נבדקת מול
``_latest_per_file_page`` עצמו. בלי מונגו: המדידה עצמה משנה את השרת, ולא רצה ב-CI שמריץ במקביל.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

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
