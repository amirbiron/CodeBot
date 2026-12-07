"""תקרת המיון בזיכרון של שרת המונגו — פרמטר של **כל השרת**, ולכן נעילה אחת לכל מי שמשנה אותו.

``internalQueryMaxBlockingSortMemoryUsageBytes`` נקבע ב-``setParameter`` על השרת כולו, ולא על חיבור.
בדיקות שמקטינות אותו כדי לשחזר את Atlas Flex — ``flex_budget`` ב-``tests/test_files_list_one_row_per_file.py``
ו-``flex_db`` ב-``tests/test_snippet_chunks_janitor_mongo.py`` — היו דורכות זו על זו כשהן רצות בתהליכים
שונים של xdist (``pytest -n``) מול אותו שרת: השנייה הייתה קוראת ב-``was`` את הערך המוקטן של הראשונה
ומחזירה **אותו** בסיום, והתקרה הייתה נשארת מוקטנת לכל שאר הריצה; או שהראשונה הייתה מחזירה את הערך
הקודם באמצע הבדיקה של השנייה. לכן משנים את הפרמטר רק דרך :func:`lowered_sort_budget`, שמחזיקה
נעילת קובץ בלעדית (``fcntl.flock``, Unix בלבד — כמו ה-CI) מהשינוי ועד שהערך הקודם חזר.
``tests/test_mongo_sort_budget_lock.py`` מריץ שני תהליכים במקביל ובודק שהערך המקורי חוזר.

**איפה קובץ הנעילה.** ב-``tmp_path_factory.getbasetemp().parent``: תחת xdist זו תיקייה שכל ה-workers
של אותה ריצה חולקים (נבדק ב-7.12.2026, pytest 8.4.2 ו-pytest-xdist 3.8.0: שני workers קיבלו את
``/tmp/pytest-of-root/pytest-2``), ובלי xdist — תיקיית הבסיס של המשתמש. ``filelock`` אינו בדרישות של
הפרויקט, ולכן ``fcntl`` מהספרייה הסטנדרטית.

**מה הנעילה לא פותרת.** בדיקה שאינה משנה את הפרמטר, ורצה באותו זמן מול אותו שרת, רואה את התקרה
המוקטנת כל עוד היא מוחזקת. היום זה לא קורה ב-CI: ב-PR הבדיקות מול מונגו אמיתי מדלגות, ו-``deploy.yml``
מריץ את החבילה בלי ``-n`` (``docs/testing.rst``, "בדיקות מול מונגו אמיתי").
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any, Iterator

PARAMETER = "internalQueryMaxBlockingSortMemoryUsageBytes"
LOCK_FILE_NAME = "codebot-mongo-sort-budget.lock"


@contextlib.contextmanager
def lowered_sort_budget(admin: Any, budget_bytes: int, lock_dir: Path) -> Iterator[None]:
    """מקטין את תקרת המיון של השרת ל-``budget_bytes`` בתוך הבלוק, ומחזיר את הערך הקודם בסיום.

    ``admin`` הוא מסד ה-``admin`` של הלקוח (``client.admin``). הנעילה נלקחת **לפני** הקריאה של הערך
    הקודם ומשתחררת רק **אחרי** שהוא חזר — כך ש-``was`` הוא תמיד הערך שהיה לפני כל הבדיקות שמשנות
    אותו, ולעולם לא הערך המוקטן של בדיקה אחרת. הערך חוזר גם כשהבדיקה נכשלה.
    """
    # ``fcntl`` בתוך הפונקציה, כמו בשאר הריפו (``services/repo_sync_service.py``): בלי Unix איסוף
    # הבדיקות עדיין עובר, ורק מי שבאמת משנה את הפרמטר נכשל — בקול, ולא ממשיך בלי נעילה.
    import fcntl

    with open(Path(lock_dir) / LOCK_FILE_NAME, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            previous = admin.command({"setParameter": 1, PARAMETER: budget_bytes})["was"]
            try:
                yield
            finally:
                admin.command({"setParameter": 1, PARAMETER: previous})
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
