"""``tests/_mongo_sort_budget.lowered_sort_budget``: שני תהליכים שמקטינים את התקרה במקביל לא דורכים זה על זה.

הבדיקה רצה בשני תהליכים אמיתיים, במקביל — כמו שני workers של xdist — ולא בשתי קריאות ברצף, שהיו
עוברות גם בלי שום נעילה (``claude-md-snippets/testing.md`` §3). "השרת" הוא קובץ JSON שמחזיק את ערך
הפרמטר, ו-``command`` שלו מתנהג כמו ``setParameter``: מחזיר את הערך הקודם ב-``was``. כל תהליך מחזיק את
התקרה המוקטנת חצי שנייה, כך שבלי הנעילה התהליך השני קורא את הערך המוקטן של הראשון כ-``was`` ומחזיר
אותו בסוף — והערך המקורי לא חוזר. בלי מונגו, ולכן רצה בכל סביבה.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

# הנעילה היא ``fcntl.flock`` — Unix בלבד. בלעדיו אין מה לבדוק כאן, והעזר עצמו נכשל בקול.
pytest.importorskip("fcntl")

ORIGINAL = 33_554_432

CHILD = r"""
import json, sys, time
sys.path.insert(0, sys.argv[1])
from _mongo_sort_budget import PARAMETER, lowered_sort_budget

state, lock_dir, budget = sys.argv[2], sys.argv[3], int(sys.argv[4])


class FileAdmin:
    def command(self, cmd):
        with open(state) as fh:
            was = json.load(fh)["value"]
        with open(state, "w") as fh:
            json.dump({"value": cmd[PARAMETER]}, fh)
        return {"was": was}


with lowered_sort_budget(FileAdmin(), budget, lock_dir):
    with open(state) as fh:
        assert json.load(fh)["value"] == budget
    time.sleep(0.5)
"""


def test_two_processes_lowering_the_budget_at_once_leave_the_original_value(tmp_path):
    state = tmp_path / "server.json"
    state.write_text(json.dumps({"value": ORIGINAL}))
    tests_dir = str(Path(__file__).resolve().parent)

    procs = [
        subprocess.Popen(
            [sys.executable, "-B", "-c", CHILD, tests_dir, str(state), str(tmp_path), str(budget)],
            env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        for budget in (1_000_000, 2_000_000)
    ]
    for proc in procs:
        _out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, err

    assert json.loads(state.read_text())["value"] == ORIGINAL
